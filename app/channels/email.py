"""Email for candidates who have no usable phone.

Email is always simulated: the message is stored and addressed to TEST_EMAIL,
and the real address is kept on the message.
"""

from __future__ import annotations

import os

from sqlmodel import Session

from app.clock import now
from app.models import Message
from app.states import record_event


def test_email() -> str:
    return os.getenv("TEST_EMAIL", "refcheck-test@example.com")


def send_email(
    session: Session,
    *,
    check_id: str,
    party: str,
    intended_address: str | None,
    body: str,
) -> Message:
    sent_to = test_email()
    message = Message(
        check_id=check_id,
        party=party,
        direction="outbound",
        channel="email",
        address_sent_to=sent_to,
        intended_address=intended_address,
        body=body,
        created_at=now(),
    )
    session.add(message)
    record_event(
        session,
        check_id,
        "email_outbound",
        {"party": party, "intended_address": intended_address, "address_sent_to": sent_to},
    )
    return message
