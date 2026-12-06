"""Build one clear check, one review, and the second client. Safe to re-run."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")
# The demo seeds dozens of messages; it must never send them for real or write into a live database.
os.environ["MESSAGING_MODE"] = "simulated"
DATABASE = Path(os.getenv("DEMO_DATABASE") or ROOT / "data" / "refcheck.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DATABASE}"
# The live mock ATS on :8001 keeps only real updates; demo updates go to a separate port.
os.environ["MOCK_ATS_URL"] = os.getenv("DEMO_MOCK_ATS_URL") or "http://127.0.0.1:8011"
# A recent weekday morning, so stage times stay in the past when the desk is opened later.
os.environ["REFCHECK_NOW"] = "2026-12-04T15:00:00+00:00"
os.environ.setdefault("TEST_PHONE", "+15555550199")

from sqlmodel import select  # noqa: E402

from app.client_config import load_client  # noqa: E402
from app.db import get_session, init_db, reset_db  # noqa: E402
from app.models import Check, Reference  # noqa: E402
from app.samples import sample_reply  # noqa: E402
from app.workflow import (  # noqa: E402
    handle_candidate_message,
    handle_reference_message,
    import_workbook,
    record_simulated_outcome,
)


def _check(session, client_id: str, candidate_id: str) -> Check:
    rows = session.exec(
        select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)
    ).all()
    return sorted(rows, key=lambda row: row.created_at)[-1]


def _finish(session, client_id: str, candidate_id: str, scenario: str) -> None:
    check_id = _check(session, client_id, candidate_id).check_id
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
    if DATABASE.exists():
        DATABASE.unlink()
    reset_db()
    init_db()
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        import_workbook(session, "metro_health_vms")
        _finish(session, "sunrise_staffing", "CAN-1001", "strong")
        _finish(session, "sunrise_staffing", "CAN-1003", "mismatch")
        _finish(session, "metro_health_vms", "CAN-1001", "strong")
        for client_id, candidate_id in (
            ("sunrise_staffing", "CAN-1001"),
            ("sunrise_staffing", "CAN-1003"),
            ("metro_health_vms", "CAN-1001"),
            ("sunrise_staffing", "CAN-1010"),
        ):
            check = _check(session, client_id, candidate_id)
            print(
                f"{check.check_id} {client_id} {candidate_id}: {check.state}"
                f" source={check.source_confidence} signal={check.candidate_signal}"
                f" result={check.overall_recommendation} reason={check.state_reason}"
            )
    print("Desk: http://127.0.0.1:8000")
    print(f"Mock ATS: {os.environ['MOCK_ATS_URL']} (start one with: uvicorn mock_ats.server:app --port 8011)")


if __name__ == "__main__":
    main()
