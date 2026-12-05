"""SMS via Twilio, or a stored message when MESSAGING_MODE=simulated.

Every send goes to TEST_PHONE. The real number is kept on the message.
"""

from __future__ import annotations

import os

from sqlmodel import Session

from app.clock import now
from app.models import Message
from app.states import record_event


def test_phone() -> str:
    return os.getenv("TEST_PHONE", "+15555550199")


def messaging_mode() -> str:
    return os.getenv("MESSAGING_MODE", "simulated")


def send_sms(
    session: Session,
    *,
    check_id: str,
    party: str,
    intended_address: str | None,
    body: str,
) -> Message:
    sent_to = test_phone()
    if messaging_mode() == "live":
        _twilio_send(sent_to, body)
    message = Message(
        check_id=check_id,
        party=party,
        direction="outbound",
        channel="sms",
        address_sent_to=sent_to,
        intended_address=intended_address,
        body=body,
        created_at=now(),
    )
    session.add(message)
    record_event(
        session,
        check_id,
        "sms_outbound",
        {"party": party, "intended_address": intended_address, "address_sent_to": sent_to},
    )
    return message


def record_inbound(
    session: Session,
    *,
    check_id: str,
    party: str,
    from_address: str | None,
    body: str,
    channel: str = "sms",
) -> Message:
    message = Message(
        check_id=check_id,
        party=party,
        direction="inbound",
        channel=channel,
        address_sent_to=None,
        intended_address=from_address,
        body=body,
        created_at=now(),
    )
    session.add(message)
    record_event(session, check_id, f"{channel}_inbound", {"party": party})
    return message


def _twilio_send(to_number: str, body: str) -> None:
    from twilio.rest import Client

    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    client.messages.create(to=to_number, from_=os.environ["TWILIO_FROM_NUMBER"], body=body)
