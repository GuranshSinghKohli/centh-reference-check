"""Build one clear check, one review, and the second client. Safe to re-run."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")
os.environ.setdefault("MESSAGING_MODE", "simulated")
os.environ.setdefault("DATABASE_URL", "sqlite:///data/refcheck.db")
# A recent weekday morning, so stage times stay in the past when the desk is opened later.
os.environ["REFCHECK_NOW"] = "2026-12-04T15:00:00+00:00"
os.environ.setdefault("TEST_PHONE", "+15555550199")

from app.client_config import load_client  # noqa: E402
from app.db import get_session, init_db, reset_db  # noqa: E402
from app.models import Check  # noqa: E402
from app.samples import sample_reply  # noqa: E402
from app.workflow import (  # noqa: E402
    handle_candidate_message,
    handle_reference_message,
    import_workbook,
    record_simulated_outcome,
)


def _finish(session, check_id: str, scenario: str) -> None:
    from sqlmodel import select
    from app.models import Reference

    client_id, candidate_id = check_id.split(":", 1)
    handle_candidate_message(session, check_id, sample_reply(load_client(client_id), candidate_id))
    refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
    for ref in refs:
        if ref.status == "contacted":
            handle_reference_message(session, ref.ref_id, "I'm free now")
    refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
    for ref in refs:
        if ref.status == "scheduled":
            record_simulated_outcome(session, ref.ref_id, scenario)


def main() -> None:
    database = ROOT / "data" / "refcheck.db"
    if database.exists():
        database.unlink()
    reset_db()
    init_db()
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        import_workbook(session, "metro_health_vms")
        _finish(session, "sunrise_staffing:CAN-1001", "strong")
        _finish(session, "sunrise_staffing:CAN-1003", "mismatch")
        _finish(session, "metro_health_vms:CAN-1001", "strong")
        for check_id in (
            "sunrise_staffing:CAN-1001",
            "sunrise_staffing:CAN-1003",
            "metro_health_vms:CAN-1001",
            "sunrise_staffing:CAN-1010",
        ):
            check = session.get(Check, check_id)
            print(
                f"{check_id}: {check.state}"
                f" source={check.source_confidence} signal={check.candidate_signal}"
                f" result={check.overall_recommendation} reason={check.state_reason}"
            )
    print("Desk: http://127.0.0.1:8000")
    print("Mock ATS: http://127.0.0.1:8001")


if __name__ == "__main__":
    main()
