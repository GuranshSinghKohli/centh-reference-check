"""Start one reference check, for one candidate. Usage: python scripts/live_check.py CLIENT_ID CANDIDATE_ID

Loads every candidate from the workbook but opens a check (and sends the first message) only for
CANDIDATE_ID. Use this in live mode, where every SMS and call goes to TEST_PHONE.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from sqlmodel import select  # noqa: E402

from app.channels.sms import messaging_mode, test_phone  # noqa: E402
from app.db import get_session, init_db  # noqa: E402
from app.doctor import clock_problem  # noqa: E402
from app.client_config import load_client  # noqa: E402
from app.models import Candidate, Check, Message  # noqa: E402
from app.workflow import import_workbook  # noqa: E402


def _without_a_check(session, client_id: str, limit: int = 5) -> list[str]:
    """Candidates in a stage this client checks who have no check here yet, as 'CAN-1004 (Name)'."""
    stages = load_client(client_id).eligible_stages
    taken = {row.candidate_id for row in session.exec(select(Check).where(Check.client_id == client_id)).all()}
    people = sorted(session.exec(select(Candidate)).all(), key=lambda person: person.candidate_id)
    return [f"{p.candidate_id} ({p.first_name} {p.last_name})" for p in people if p.hiring_stage in stages and p.candidate_id not in taken][:limit]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    client_id, candidate_id = argv
    if messaging_mode() == "live" and (problem := clock_problem(os.environ)):
        print(f"No check started: {problem}. Every stored time would be wrong; fix the clock and run again.")
        return 1
    init_db()
    with get_session() as session:
        summary = import_workbook(session, client_id, only={candidate_id})
        rows = session.exec(select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)).all()
        if not rows:
            print(f"No check opened for {candidate_id}: {summary}")
            return 1
        check = sorted(rows, key=lambda row: row.created_at)[-1]
        if summary["checks_started"] == 0:
            print(f"No new check started: {candidate_id} already has {check.check_id} ({check.state}). Cancel it on the desk to start again.")
            spare = _without_a_check(session, client_id)
            print(f"Candidates at {client_id} with no check yet: {', '.join(spare)}" if spare else f"Every eligible candidate at {client_id} already has a check.")
        else:
            print(f"Started {check.check_id} for {candidate_id} at {client_id}: {check.state} {check.state_reason or ''}".rstrip())
            first = session.exec(select(Message).where(Message.check_id == check.check_id, Message.direction == "outbound")).first()
            if first:
                print(f"First message: {first.channel} to {first.address_sent_to} ({first.status}), intended {first.intended_address}")
    print(f"MESSAGING_MODE={messaging_mode()}, TEST_PHONE={test_phone()}")
    print(f"Desk: http://127.0.0.1:{os.getenv('PORT', '8000')}/checks/{check.check_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
