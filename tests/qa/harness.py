"""Shared QA helpers: a fake clock, a candidate with contacted references, and checks on when a call fires."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from app.client_config import load_client
from app.clock import as_utc, now
from app.models import CallAttempt, Check, Message, Reference
from app.samples import sample_reply
from app.workflow import handle_candidate_message, handle_inbound_sms, import_workbook, run_due

ET = ZoneInfo("America/New_York")
# Wednesday 9 Dec 2026, 10:00 AM in New York: inside both clients' call windows.
WED_10AM = datetime(2026, 12, 9, 10, 0, tzinfo=ET)
ATS_POSTS: list[dict] = []


def et(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=ET).astimezone(timezone.utc)


class Clock:
    """Drives app.clock.now() through REFCHECK_NOW."""

    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch

    def set(self, moment: datetime) -> None:
        self.monkeypatch.setenv("REFCHECK_NOW", as_utc(moment).isoformat())

    def advance(self, **delta) -> datetime:
        moment = now() + timedelta(**delta)
        self.set(moment)
        return moment


def phone() -> str:
    return os.environ["TEST_PHONE"]


def start(session: Session, client_id: str = "sunrise_staffing", candidate_id: str = "CAN-1001") -> Check:
    import_workbook(session, client_id, only={candidate_id})
    return session.exec(select(Check).where(Check.candidate_id == candidate_id, Check.client_id == client_id)).one()


def contacted(session: Session, client_id: str = "sunrise_staffing", candidate_id: str = "CAN-1001") -> tuple[Check, dict[str, Reference]]:
    """A check whose references have all been sent the "Hi Dana..." text, keyed by first name."""
    check = start(session, client_id, candidate_id)
    handle_candidate_message(session, check.check_id, sample_reply(load_client(client_id), candidate_id))
    refs = session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()
    return check, {ref.name.split()[0]: ref for ref in refs}


def reply(session: Session, body: str) -> None:
    """The reference texts back from the test phone, exactly like the Twilio webhook."""
    handle_inbound_sms(session, phone(), body)


def messages(session: Session, check_id: str, party: str | None = None, direction: str = "outbound") -> list[Message]:
    query = select(Message).where(Message.check_id == check_id, Message.direction == direction)
    if party:
        query = query.where(Message.party == party)
    return list(session.exec(query.order_by(Message.created_at, Message.id)).all())


def last_text(session: Session, check_id: str, party: str | None = None) -> str:
    rows = messages(session, check_id, party)
    return rows[-1].body if rows else ""


def attempts(session: Session, ref_id: str) -> list[CallAttempt]:
    return list(session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id).order_by(CallAttempt.id)).all())


def local(moment: datetime | None, tz: str = "America/New_York") -> str:
    if moment is None:
        return "None"
    return as_utc(moment).astimezone(ZoneInfo(tz)).strftime("%a %b %-d %H:%M %Z")


def fires_at(session: Session, clock: Clock, ref_id: str, when: datetime) -> str:
    """'exact' when no call starts a second before `when` and one starts at `when`; otherwise what happened."""
    before = len(attempts(session, ref_id))
    clock.set(as_utc(when) - timedelta(seconds=1))
    run_due(session)
    session.expire_all()
    if len(attempts(session, ref_id)) != before:
        return f"fired early at {local(now())}"
    clock.set(when)
    run_due(session)
    session.expire_all()
    rows = attempts(session, ref_id)
    if len(rows) != before + 1:
        return f"did not fire at {local(when)} ({len(rows) - before} calls)"
    started = as_utc(rows[-1].started_at)
    late = (started - as_utc(when)).total_seconds()
    if not 0 <= late <= 60:
        return f"fired {late:.0f}s off"
    return "exact"
