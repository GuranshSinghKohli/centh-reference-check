"""SMS via Twilio, or a stored message when MESSAGING_MODE=simulated.

Every send goes to TEST_PHONE. The real number is kept on the message.
"""

from __future__ import annotations

import os
import re

from sqlmodel import Session

from app.clock import now
from app.models import Message
from app.states import record_event


def test_phone() -> str:
    return os.getenv("TEST_PHONE", "+15555550199")


def messaging_mode() -> str:
    return os.getenv("MESSAGING_MODE", "simulated")


ROUTING_CODES = re.compile(r"\s*(?:Keep this code in the reply:\s*)?\b(?:check:CHK-[A-Z0-9]+|ref:[0-9a-f]{12})\b")


def show_routing_codes() -> bool:
    return os.getenv("SHOW_ROUTING_CODES", "").strip() == "1"


def without_routing_codes(body: str) -> str:
    """Replies route by the sender's number; the codes only help when debugging."""
    if show_routing_codes():
        return body
    return ROUTING_CODES.sub("", body).strip()


def send_sms(
    session: Session,
    *,
    check_id: str,
    party: str,
    intended_address: str | None,
    body: str,
) -> Message:
    body = without_routing_codes(body)
    sent_to = test_phone()
    status, provider_id, error = "simulated", None, None
    if messaging_mode() == "live":
        try:
            provider_id = _twilio_send(sent_to, body)
            status = "sent"
        except Exception as exc:
            # A failed send must not roll back the workflow step; nudges resend later.
            code = getattr(exc, "code", None)
            status, error = "failed", (f"Twilio error {code}: " if code else "") + f"{type(exc).__name__}: {exc}"[:300]
    message = Message(
        check_id=check_id,
        party=party,
        direction="outbound",
        channel="sms",
        address_sent_to=sent_to,
        intended_address=intended_address,
        body=body,
        status=status,
        provider_id=provider_id,
        created_at=now(),
    )
    session.add(message)
    record_event(
        session,
        check_id,
        "sms_outbound" if error is None else "sms_failed",
        {"party": party, "intended_address": intended_address, "address_sent_to": sent_to, "status": status, "provider_id": provider_id}
        | ({"error": error} if error else {}),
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
        status="received",
        created_at=now(),
    )
    session.add(message)
    record_event(session, check_id, f"{channel}_inbound", {"party": party})
    return message


def twilio_client():
    from twilio.http.http_client import TwilioHttpClient
    from twilio import rest

    return rest.Client(
        os.environ["TWILIO_ACCOUNT_SID"],
        os.environ["TWILIO_AUTH_TOKEN"],
        http_client=TwilioHttpClient(timeout=10),
    )


def _twilio_send(to_number: str, body: str) -> str:
    created = twilio_client().messages.create(to=to_number, from_=os.environ["TWILIO_FROM_NUMBER"], body=body)
    return created.sid
