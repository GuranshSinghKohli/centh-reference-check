"""Seed one named backup scenario per demo talking point, in its own database. Safe to re-run."""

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


RING_PHONE = "+1 202-555-7001"  # CAN-1001's first reference, reused by CAN-1002's

# (name, client, candidate, simulated call, how the candidate's reply is changed)
SCENARIOS = [
    ("Clear", "sunrise_staffing", "CAN-1001", "strong", None),
    ("Review – low source", "sunrise_staffing", "CAN-1003", "mismatch", None),
    ("Review – reference ring", "sunrise_staffing", "CAN-1002", "strong", "ring"),
    ("Review – identity mismatch", "sunrise_staffing", "CAN-1004", "identity", None),
    ("Review – concerning signal", "sunrise_staffing", "CAN-1005", "concerning", None),
    ("Redaction example", "sunrise_staffing", "CAN-1009", "protected", None),
    ("Not enough references", "sunrise_staffing", "CAN-1006", "failed", None),
    ("Metro Health check", "metro_health_vms", "CAN-1001", "strong", None),
]


def _reply(client_id: str, candidate_id: str, change: str | None) -> str:
    reply = sample_reply(load_client(client_id), candidate_id)
    if change == "ring":
        first, *rest = reply.splitlines()
        parts = first.split(" | ")
        parts[6] = RING_PHONE
        reply = "\n".join([" | ".join(parts), *rest])
    return reply


def _finish(session, client_id: str, candidate_id: str, scenario: str, change: str | None = None) -> Check:
    check_id = _check(session, client_id, candidate_id).check_id
    handle_candidate_message(session, check_id, _reply(client_id, candidate_id, change))
    refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
    for ref in refs:
        if ref.status == "contacted":
            handle_reference_message(session, ref.ref_id, "I'm free now")
    # A failed call is retried once, so "failed" needs two no-answers before the reference is unreachable.
    for _ in range(2 if scenario == "failed" else 1):
        refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
        for ref in refs:
            if ref.status == "scheduled":
                record_simulated_outcome(session, ref.ref_id, scenario)
    session.expire_all()
    return session.get(Check, check_id)


def main() -> None:
    if DATABASE.exists():
        DATABASE.unlink()
    reset_db()
    init_db()
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        import_workbook(session, "metro_health_vms")
        for name, client_id, candidate_id, scenario, change in SCENARIOS:
            check = _finish(session, client_id, candidate_id, scenario, change)
            print(
                f"{name}: {check.check_id} {client_id} {candidate_id} {check.state}"
                f" result={check.overall_recommendation} source={check.source_confidence}"
                f" signal={check.candidate_signal} reason={check.state_reason} flags={','.join(check.flags or []) or '-'}"
            )
    print(f"Database: {DATABASE}")
    print("Desk: http://127.0.0.1:8000")
    print(f"Mock ATS: {os.environ['MOCK_ATS_URL']} (start one with: uvicorn mock_ats.server:app --port 8011)")


if __name__ == "__main__":
    main()
