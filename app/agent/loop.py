"""Kestrel agent loop: plan → act → observe → reflect.

Not a one-shot VLM call. Each cycle calls tools, checks weak reads, and chooses
reshoot / ask_closer / reconcile / move_on / flag_escalate / complete.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.accounts import resolve_account
from app.agent.reflect import build_field_summary, reflect
from app.agent.state import AgentState
from app.agent.tools import (
    tool_extract_frames,
    tool_ground,
    tool_observe_frames,
    tool_reconcile_skus,
)
from app.config import settings
from app.models import CaptureClip, ShelfAudit, VisitSession
from app.schema import AgentAction, AgentPhase, Zone, audit_to_dict, empty_audit


@dataclass
class ClipInput:
    zone: Zone
    media_path: str


@dataclass
class LoopResult:
    session_id: int
    audit_id: int | None
    status: str
    guidance: list[str]
    audit: dict[str, Any]
    steps: list[dict[str, Any]]
    awaiting_reshoot_zone: str | None


def run_agent_loop(
    db: Session,
    clips: list[ClipInput],
    store_hint: str | None = None,
    session_id: int | None = None,
) -> LoopResult:
    session = _load_or_create_session(db, session_id, store_hint)
    state = AgentState.from_persistable(session.agent_state)
    state.store_hint = store_hint or state.store_hint

    account = resolve_account(db, state.store_hint)
    if account:
        session.account_id = account.id
        state.audit.account_id = account.id
        state.audit.store = account.name
        state.audit.store_code = account.store_code
    else:
        state.audit.store = state.store_hint

    state.audit.session_id = session.id
    steps_log: list[dict[str, Any]] = []

    # --- PLAN ---
    state.phase = AgentPhase.PLAN
    if not state.pending_zones:
        provided = [c.zone for c in clips]
        state.planned_zones = _plan_zones(provided)
        state.pending_zones = list(state.planned_zones)
    steps_log.append(
        {
            "phase": "plan",
            "planned_zones": state.planned_zones,
            "pending_zones": state.pending_zones,
            "reason": "Cover visit zones; prefer provided clips order, fill gaps from standard set",
        }
    )

    clips_by_zone: dict[str, list[ClipInput]] = {}
    for c in clips:
        clips_by_zone.setdefault(c.zone, []).append(c)

    # Persist only new clips for this call (resume-safe)
    new_rows: list[CaptureClip] = []
    for clip in clips:
        frames = tool_extract_frames(clip.media_path, clip.zone)
        row = CaptureClip(
            session_id=session.id,
            zone=clip.zone,
            video_path=clip.media_path,
            frame_paths=frames,
        )
        db.add(row)
        new_rows.append(row)
        if clip.media_path not in state.audit.source_video_paths:
            state.audit.source_video_paths.append(clip.media_path)
    db.commit()
    for row in new_rows:
        db.refresh(row)

    # Process newly uploaded clips through act→observe→reflect
    for row in new_rows:
        if state.step >= settings.max_agent_steps:
            break

        # --- ACT ---
        state.phase = AgentPhase.ACT
        state.step += 1
        state.current_zone = row.zone  # type: ignore[assignment]
        frame_paths = list(row.frame_paths or [])
        steps_log.append(
            {
                "phase": "act",
                "step": state.step,
                "tool": "observe_frames",
                "zone": row.zone,
                "frames": len(frame_paths),
            }
        )

        observations = tool_observe_frames(frame_paths, zone=row.zone)  # type: ignore[arg-type]
        state.observations.extend(observations)

        # --- OBSERVE (ground into schema) ---
        state.phase = AgentPhase.OBSERVE
        state.audit = tool_ground(
            db,
            state.audit,
            observations,
            expected_zones=list(state.planned_zones),
        )
        steps_log.append(
            {
                "phase": "observe",
                "step": state.step,
                "skus": len(state.audit.skus_observed),
                "quality": sorted({q for o in observations for q in o.quality_issues}),
                "readability": [o.overall_readability for o in observations],
            }
        )

        # --- REFLECT ---
        state.phase = AgentPhase.REFLECT
        if row.zone in state.pending_zones:
            state.pending_zones = [z for z in state.pending_zones if z != row.zone]

        decision = reflect(
            audit=state.audit,
            latest=observations,
            pending_zones=state.pending_zones,
            planned_zones=state.planned_zones,
            step=state.step,
        )
        state.last_decision_reason = decision.reason
        action = AgentAction(
            step=state.step,
            action=decision.next_action,
            reason=decision.reason,
            zone=decision.target_zone,
            guidance_to_rep=decision.guidance_to_rep,
        )
        state.audit.actions_taken.append(action)
        if decision.guidance_to_rep:
            state.guidance.append(decision.guidance_to_rep)
            session.guidance = list(state.guidance)

        steps_log.append(
            {
                "phase": "reflect",
                "step": state.step,
                "decision": decision.model_dump(),
            }
        )

        if decision.next_action == "reconcile":
            state.audit = tool_reconcile_skus(state.audit)
            state.audit = tool_ground(db, state.audit, [], expected_zones=list(state.planned_zones))
            steps_log.append({"phase": "act", "tool": "reconcile_skus", "step": state.step})

        if decision.next_action in ("reshoot", "ask_closer"):
            state.awaiting_reshoot_zone = row.zone  # type: ignore[assignment]
            if row.zone not in state.pending_zones:
                state.pending_zones.insert(0, row.zone)  # type: ignore[arg-type]
            session.status = "interrupted"
            state.audit.visit_status = "interrupted"
            state.audit.field_summary = build_field_summary(state.audit)
            _persist_state(db, session, state)
            return LoopResult(
                session_id=session.id,
                audit_id=_upsert_audit(db, session, state, finalize=False),
                status=session.status,
                guidance=state.guidance,
                audit=audit_to_dict(state.audit),
                steps=steps_log,
                awaiting_reshoot_zone=state.awaiting_reshoot_zone,
            )

        state.awaiting_reshoot_zone = None

        if decision.visit_complete or decision.next_action in ("complete", "flag_escalate"):
            break

    # Final summary + persist
    state.audit.field_summary = build_field_summary(state.audit)
    # Zones still pending → interrupted / incomplete rather than inventing coverage
    if state.pending_zones:
        session.status = "interrupted"
        state.audit.visit_status = "interrupted"
        state.guidance.append(
            "Session paused with zones still open: "
            + ", ".join(z.replace("_", " ") for z in state.pending_zones)
            + ". Resume by uploading those clips."
        )
    else:
        session.status = "completed"
        state.audit.visit_status = "completed"
        state.phase = AgentPhase.DONE

    if not state.audit.field_summary:
        state.audit.field_summary = build_field_summary(state.audit)

    audit_id = _upsert_audit(db, session, state, finalize=True)
    _persist_state(db, session, state)

    return LoopResult(
        session_id=session.id,
        audit_id=audit_id,
        status=session.status,
        guidance=state.guidance,
        audit=audit_to_dict(state.audit),
        steps=steps_log,
        awaiting_reshoot_zone=state.awaiting_reshoot_zone,
    )


def resume_agent_loop(
    db: Session,
    session_id: int,
    clips: list[ClipInput],
    store_hint: str | None = None,
) -> LoopResult:
    return run_agent_loop(db, clips=clips, store_hint=store_hint, session_id=session_id)


def _plan_zones(provided: list[Zone]) -> list[Zone]:
    standard: list[Zone] = ["aisle", "endcap", "cooler", "back_stock"]
    ordered: list[Zone] = []
    for z in provided:
        if z not in ordered:
            ordered.append(z)
    for z in standard:
        if z not in ordered:
            ordered.append(z)
    return ordered


def _load_or_create_session(
    db: Session, session_id: int | None, store_hint: str | None
) -> VisitSession:
    if session_id:
        session = db.get(VisitSession, session_id)
        if not session:
            raise ValueError(f"Unknown session_id={session_id}")
        return session

    account = resolve_account(db, store_hint)
    session = VisitSession(
        account_id=account.id if account else None,
        status="in_progress",
        agent_state=AgentState(store_hint=store_hint, audit=empty_audit()).to_persistable(),
        guidance=[],
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _persist_state(db: Session, session: VisitSession, state: AgentState) -> None:
    session.agent_state = state.to_persistable()
    session.guidance = list(state.guidance)
    db.add(session)
    db.commit()


def _upsert_audit(
    db: Session, session: VisitSession, state: AgentState, finalize: bool
) -> int | None:
    account_id = session.account_id
    if account_id is None:
        # Still persist audit payload on session state; skip FK row until resolved
        if not finalize:
            return None
        # Create audit only when account resolved
        return None

    existing = db.query(ShelfAudit).filter(ShelfAudit.session_id == session.id).one_or_none()
    payload = audit_to_dict(state.audit)
    paths = list(state.audit.source_video_paths)
    if existing:
        existing.record = payload
        existing.source_video_paths = paths
        existing.account_id = account_id
        db.add(existing)
        db.commit()
        return existing.id

    row = ShelfAudit(
        session_id=session.id,
        account_id=account_id,
        record=payload,
        source_video_paths=paths,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.id