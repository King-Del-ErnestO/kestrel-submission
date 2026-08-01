"""Minimal FastAPI harness — rough screen on purpose."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.accounts import list_accounts, resolve_account
from app.agent.loop import ClipInput, resume_agent_loop, run_agent_loop
from app.config import settings
from app.db import get_db, init_db
from app.models import ShelfAudit, VisitSession
from app.seed import seed_reference_data
from app.schema import Zone


app = FastAPI(title="Kestrel", description="Field vision shelf-audit agent")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def on_startup() -> None:
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    init_db()
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        seed_reference_data(db)
    finally:
        db.close()


@app.get("/", response_class=HTMLResponse)
def index() -> Any:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Kestrel</h1><p>static/index.html missing</p>")
    return FileResponse(index_path)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/accounts")
def api_accounts(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [
        {
            "id": a.id,
            "store_code": a.store_code,
            "name": a.name,
            "banner": a.banner,
            "city": a.city,
            "state": a.state,
        }
        for a in list_accounts(db)
    ]


@app.get("/api/sessions/{session_id}")
def get_session(session_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    session = db.get(VisitSession, session_id)
    if not session:
        raise HTTPException(404, "session not found")
    audit = db.query(ShelfAudit).filter(ShelfAudit.session_id == session_id).one_or_none()
    return {
        "id": session.id,
        "status": session.status,
        "account_id": session.account_id,
        "guidance": session.guidance,
        "agent_state": session.agent_state,
        "audit": audit.record if audit else None,
        "audit_id": audit.id if audit else None,
    }


@app.get("/api/audits/{audit_id}")
def get_audit(audit_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    audit = db.get(ShelfAudit, audit_id)
    if not audit:
        raise HTTPException(404, "audit not found")
    return {
        "id": audit.id,
        "session_id": audit.session_id,
        "account_id": audit.account_id,
        "source_video_paths": audit.source_video_paths,
        "record": audit.record,
        "created_at": audit.created_at.isoformat() if audit.created_at else None,
    }


@app.post("/api/visits")
async def start_visit(
    store_hint: str = Form(...),
    zones: str = Form(...),  # JSON list aligned with files order
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    zone_list = _parse_zones(zones)
    if len(zone_list) != len(files):
        raise HTTPException(400, "zones JSON length must match files count")

    account = resolve_account(db, store_hint)
    if not account:
        raise HTTPException(
            400,
            f"Could not resolve store/account from hint '{store_hint}'. "
            "Try KWIK-1042, FreshFare, or Corner Pantry.",
        )

    clips = await _save_clips(files, zone_list)
    result = run_agent_loop(db, clips=clips, store_hint=store_hint)
    return {
        "session_id": result.session_id,
        "audit_id": result.audit_id,
        "status": result.status,
        "guidance": result.guidance,
        "awaiting_reshoot_zone": result.awaiting_reshoot_zone,
        "steps": result.steps,
        "audit": result.audit,
        "resolved_account": {
            "id": account.id,
            "store_code": account.store_code,
            "name": account.name,
        },
    }


@app.post("/api/visits/{session_id}/resume")
async def resume_visit(
    session_id: int,
    zones: str = Form(...),
    files: list[UploadFile] = File(...),
    store_hint: str | None = Form(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    session = db.get(VisitSession, session_id)
    if not session:
        raise HTTPException(404, "session not found")

    zone_list = _parse_zones(zones)
    if len(zone_list) != len(files):
        raise HTTPException(400, "zones JSON length must match files count")

    clips = await _save_clips(files, zone_list)
    result = resume_agent_loop(db, session_id=session_id, clips=clips, store_hint=store_hint)
    return {
        "session_id": result.session_id,
        "audit_id": result.audit_id,
        "status": result.status,
        "guidance": result.guidance,
        "awaiting_reshoot_zone": result.awaiting_reshoot_zone,
        "steps": result.steps,
        "audit": result.audit,
    }


def _parse_zones(zones: str) -> list[Zone]:
    try:
        raw = json.loads(zones)
    except json.JSONDecodeError as e:
        raise HTTPException(400, f"zones must be JSON array: {e}") from e
    if not isinstance(raw, list) or not raw:
        raise HTTPException(400, "zones must be a non-empty JSON array")
    allowed = {"aisle", "endcap", "cooler", "back_stock"}
    out: list[Zone] = []
    for z in raw:
        z = str(z).strip().lower().replace(" ", "_")
        if z not in allowed:
            raise HTTPException(400, f"invalid zone '{z}'")
        out.append(z)  # type: ignore[arg-type]
    return out


async def _save_clips(files: list[UploadFile], zones: list[Zone]) -> list[ClipInput]:
    clips: list[ClipInput] = []
    for upload, zone in zip(files, zones, strict=True):
        suffix = Path(upload.filename or "clip.bin").suffix or ".jpg"
        dest = settings.upload_path / f"{zone}_{uuid.uuid4().hex}{suffix}"
        with dest.open("wb") as f:
            shutil.copyfileobj(upload.file, f)
        clips.append(ClipInput(zone=zone, media_path=str(dest)))
    return clips