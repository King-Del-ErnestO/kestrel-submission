"""Run a multi-zone visit against fixtures without the browser."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agent.loop import ClipInput, run_agent_loop  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.seed import seed_reference_data  # noqa: E402


def main() -> None:
    fixtures = ROOT / "fixtures" / "messy"
    if not (fixtures / "aisle.jpg").exists():
        import subprocess

        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "make_sample_media.py")])

    init_db()
    db = SessionLocal()
    try:
        seed_reference_data(db)
        clips = [
            ClipInput(zone="aisle", media_path=str(fixtures / "aisle.jpg")),
            ClipInput(zone="endcap", media_path=str(fixtures / "endcap.jpg")),
            ClipInput(zone="cooler", media_path=str(fixtures / "cooler.jpg")),
        ]
        result = run_agent_loop(db, clips=clips, store_hint="KWIK-1042")
        print(json.dumps(
            {
                "session_id": result.session_id,
                "audit_id": result.audit_id,
                "status": result.status,
                "guidance": result.guidance,
                "awaiting_reshoot_zone": result.awaiting_reshoot_zone,
                "actions": result.audit.get("actions_taken"),
                "field_summary": result.audit.get("field_summary"),
                "confidence": result.audit.get("confidence"),
            },
            indent=2,
        ))
    finally:
        db.close()


if __name__ == "__main__":
    main()