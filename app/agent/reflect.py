"""Reflect: decide next action from grounded audit + latest observations.

Heuristic-first so decisions are defendable; optional LLM assist for guidance phrasing.
"""

from __future__ import annotations

import json

from openai import OpenAI

from app.config import settings
from app.schema import AgentDecision, FrameObservation, ShelfAuditRecord, Zone


def reflect(
    audit: ShelfAuditRecord,
    latest: list[FrameObservation],
    pending_zones: list[Zone],
    planned_zones: list[Zone],
    step: int,
) -> AgentDecision:
    weak = settings.confidence_weak_threshold
    quality = {q for o in latest for q in o.quality_issues}
    avg_read = sum(o.overall_readability for o in latest) / len(latest) if latest else 0.0
    zone: Zone | None = latest[0].zone if latest else None

    weak_fields = [
        name
        for name, fc in audit.confidence.items()
        if fc.status in ("unknown", "partial") or fc.value < weak
    ]

    # Priority 1: unreadable frame → ask for reshoot / closer angle
    severe = quality & {"glare", "blur", "motion", "occlusion", "thumb"}
    if latest and avg_read < weak and severe:
        action = "reshoot" if "glare" in severe or "blur" in severe or "motion" in severe else "ask_closer"
        guidance = _guidance(
            action=action,
            zone=zone or "unknown",
            quality=sorted(severe),
            weak_fields=weak_fields,
        )
        return AgentDecision(
            next_action=action,  # type: ignore[arg-type]
            reason=f"Weak read (readability={avg_read:.2f}) with issues: {sorted(severe)}",
            target_zone=zone,
            guidance_to_rep=guidance,
            weak_fields=weak_fields,
            should_persist=True,
            visit_complete=False,
        )

    if latest and avg_read < weak:
        guidance = _guidance("ask_closer", zone or "unknown", sorted(quality), weak_fields)
        return AgentDecision(
            next_action="ask_closer",
            reason=f"Partial read (readability={avg_read:.2f}); need closer angle before guessing",
            target_zone=zone,
            guidance_to_rep=guidance,
            weak_fields=weak_fields,
            should_persist=True,
            visit_complete=False,
        )

    # Priority 2: reconcile if same SKU identity appears with conflicting confidence
    if _needs_reconcile(audit):
        return AgentDecision(
            next_action="reconcile",
            reason="Same SKU seen across frames/zones with conflicting detail — reconcile before closing",
            target_zone=zone,
            guidance_to_rep=None,
            weak_fields=weak_fields,
            should_persist=False,
            visit_complete=False,
        )

    # Priority 3: more planned zones remaining
    if pending_zones:
        nxt = pending_zones[0]
        return AgentDecision(
            next_action="move_on",
            reason=f"Zone {zone} acceptable enough; continue to {nxt}",
            target_zone=nxt,
            guidance_to_rep=f"Got a usable read on {zone}. Next: capture the {nxt.replace('_', ' ')}.",
            weak_fields=weak_fields,
            should_persist=True,
            visit_complete=False,
        )

    # Priority 4: critical gaps after all zones → flag
    critical_unknown = [
        f
        for f in ("skus_observed", "out_of_stocks")
        if audit.confidence.get(f) and audit.confidence[f].status == "unknown"
    ]
    if critical_unknown or (not audit.skus_observed and step > 0):
        return AgentDecision(
            next_action="flag_escalate",
            reason="Visit coverage done but critical fields remain unknown — escalate, do not invent",
            target_zone=None,
            guidance_to_rep=(
                "I couldn't build a reliable SKU read from this visit. "
                "Flagging for review — please reshoot the weakest zone when you can."
            ),
            weak_fields=weak_fields,
            should_persist=True,
            visit_complete=True,
        )

    return AgentDecision(
        next_action="complete",
        reason="Planned zones covered; writing structured audit with honest confidence gaps",
        target_zone=None,
        guidance_to_rep=None,
        weak_fields=weak_fields,
        should_persist=True,
        visit_complete=True,
    )


def build_field_summary(audit: ShelfAuditRecord) -> str:
    parts: list[str] = []
    store = audit.store or audit.store_code or "Unresolved account"
    parts.append(f"Visit audit for {store}.")

    if audit.skus_observed:
        top = ", ".join(
            f"{s.brand} {s.product}" + (f" ({s.size_or_pack})" if s.size_or_pack else "")
            for s in audit.skus_observed[:6]
        )
        parts.append(f"On shelf: {top}.")
    else:
        parts.append("On shelf: unable to confirm SKUs from available footage.")

    oos = [o for o in audit.out_of_stocks if o.evidence == "empty_facing"]
    missing = [o for o in audit.out_of_stocks if o.evidence == "missing_expected"]
    if oos:
        parts.append(f"Empty facings noted in {', '.join(sorted({o.zone for o in oos}))}.")
    if missing:
        soft = ", ".join(f"{m.brand} {m.product}" for m in missing[:4] if m.product)
        parts.append(
            f"Possibly missing vs our list (low confidence — not proven from footage): {soft}."
        )

    if audit.share_of_shelf.ours_pct is not None:
        parts.append(
            f"Rough share of shelf: ours ~{audit.share_of_shelf.ours_pct}% / "
            f"theirs ~{audit.share_of_shelf.theirs_pct}%."
        )

    if audit.competitor_activity:
        parts.append("Competitor: " + "; ".join(c.description for c in audit.competitor_activity[:3]) + ".")

    unsure = [
        f"{name} ({fc.status}, {fc.value:.2f})"
        for name, fc in audit.confidence.items()
        if fc.status != "filled"
    ]
    if unsure:
        parts.append("Unsure about: " + "; ".join(unsure) + ".")

    if audit.zones_missing:
        parts.append(
            "Zones not captured: " + ", ".join(z.replace("_", " ") for z in audit.zones_missing) + "."
        )

    return " ".join(parts)


def _needs_reconcile(audit: ShelfAuditRecord) -> bool:
    by_id: dict[str, list[float]] = {}
    for s in audit.skus_observed:
        key = s.matched_sku_code or f"{s.brand}|{s.product}"
        by_id.setdefault(key, []).append(s.confidence)
    for confs in by_id.values():
        if len(confs) >= 2 and max(confs) - min(confs) >= 0.35:
            return True
    return False


def _guidance(action: str, zone: str, quality: list[str], weak_fields: list[str]) -> str:
    zone_l = zone.replace("_", " ")
    key = (settings.openai_api_key or "").strip()
    live = key and key not in {"sk-...", "sk-xxx", "changeme"} and not key.endswith("...")
    if live:
        try:
            return _llm_guidance(action, zone_l, quality, weak_fields)
        except Exception:
            pass

    if action == "reshoot":
        why = ", ".join(quality) if quality else "poor readability"
        return f"I couldn't reliably read the {zone_l} ({why}). Reshoot it — steadier, less glare, fill the frame."
    if action == "ask_closer":
        return f"I need a closer angle on the {zone_l} — especially the bottom row / price tags."
    return f"Please capture the {zone_l} again when you can."


def _llm_guidance(action: str, zone: str, quality: list[str], weak_fields: list[str]) -> str:
    client = OpenAI(api_key=settings.openai_api_key)
    prompt = {
        "action": action,
        "zone": zone,
        "quality_issues": quality,
        "weak_fields": weak_fields,
        "tone": "plain language to a field rep holding a phone in an aisle; one or two sentences",
    }
    resp = client.chat.completions.create(
        model=settings.kestrel_reasoning_model,
        temperature=0.3,
        messages=[
            {
                "role": "system",
                "content": "Write brief mid-capture guidance for a merchandising rep. No fluff.",
            },
            {"role": "user", "content": json.dumps(prompt)},
        ],
    )
    return (resp.choices[0].message.content or "").strip()