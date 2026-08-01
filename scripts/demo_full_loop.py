"""Full offline story: weak endcap → ask_closer → reshoot → cooler glare → reshoot → complete."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agent.loop import ClipInput, resume_agent_loop, run_agent_loop  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.seed import seed_reference_data  # noqa: E402


def main() -> None:
    fixtures = ROOT / "fixtures" / "messy"
    init_db()
    db = SessionLocal()
    try:
        seed_reference_data(db)

        print("=== Visit start: aisle + weak endcap ===")
        r1 = run_agent_loop(
            db,
            clips=[
                ClipInput(zone="aisle", media_path=str(fixtures / "aisle.jpg")),
                ClipInput(zone="endcap", media_path=str(fixtures / "endcap.jpg")),
            ],
            store_hint="KWIK-1042",
        )
        print(json.dumps({"status": r1.status, "awaiting": r1.awaiting_reshoot_zone, "guidance": r1.guidance}, indent=2))

        print("\n=== Resume: clearer endcap + weak cooler ===")
        r2 = resume_agent_loop(
            db,
            session_id=r1.session_id,
            clips=[
                ClipInput(zone="endcap", media_path=str(fixtures / "aisle.jpg")),  # clearer substitute
                ClipInput(zone="cooler", media_path=str(fixtures / "cooler.jpg")),
            ],
        )
        print(json.dumps({"status": r2.status, "awaiting": r2.awaiting_reshoot_zone, "guidance": r2.guidance[-2:]}, indent=2))

        print("\n=== Resume: clearer cooler + back_stock -> close ===")
        r3 = resume_agent_loop(
            db,
            session_id=r1.session_id,
            clips=[
                ClipInput(zone="cooler", media_path=str(fixtures / "aisle.jpg")),  # clearer substitute
                ClipInput(zone="back_stock", media_path=str(fixtures / "back_stock.jpg")),
            ],
        )
        print(
            json.dumps(
                {
                    "status": r3.status,
                    "audit_id": r3.audit_id,
                    "actions": [a["action"] for a in r3.audit.get("actions_taken", [])],
                    "field_summary": r3.audit.get("field_summary"),
                    "zones_covered": r3.audit.get("zones_covered"),
                    "zones_missing": r3.audit.get("zones_missing"),
                },
                indent=2,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()