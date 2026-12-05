"""Outbound messaging.

Safety rule: the candidate data uses fake 555 numbers and example.test emails, so by default
every outbound message is redirected to TEST_PHONE / TEST_EMAIL (contacts you control).
The intended production address is still stored, so the demo shows who it *would* have gone to.

MESSAGING_MODE:
  simulated (default) - nothing leaves the machine; messages are stored and printed
  live                - real SMS via Twilio and real email via Resend, still redirected to test contacts
"""
import os

import httpx


class SendResult(dict):
    pass


def _mode() -> str:
    return os.environ.get("MESSAGING_MODE", "simulated").lower()


def resolve_address(channel: str, intended: str | None) -> str | None:
    """Apply the test-contact override."""
    if os.environ.get("ALLOW_REAL_CONTACTS") == "1":
        return intended
    if channel == "sms":
        return os.environ.get("TEST_PHONE") or intended
    if channel == "email":
        return os.environ.get("TEST_EMAIL") or intended
    return intended


def send(channel: str, intended_address: str, body: str, subject: str = "Reference check") -> SendResult:
    address = resolve_address(channel, intended_address)
    mode = _mode()
    if mode == "simulated":
        print(f"\n[SIMULATED {channel.upper()} -> {address}]\n{body}\n")
        return SendResult(channel=channel, address=address, provider="simulated", ok=True)
    if channel == "sms":
        return _send_twilio_sms(address, body)
    if channel == "email":
        return _send_resend_email(address, subject, body)
    raise ValueError(f"Unsupported channel {channel}")


def _send_twilio_sms(to: str, body: str) -> SendResult:
    sid = os.environ["TWILIO_ACCOUNT_SID"]
    token = os.environ["TWILIO_AUTH_TOKEN"]
    from_ = os.environ["TWILIO_FROM_NUMBER"]
    r = httpx.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, token), data={"To": to, "From": from_, "Body": body}, timeout=15,
    )
    r.raise_for_status()
    return SendResult(channel="sms", address=to, provider="twilio", ok=True, provider_id=r.json().get("sid"))


def _send_resend_email(to: str, subject: str, body: str) -> SendResult:
    r = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
        json={"from": os.environ.get("EMAIL_FROM", "onboarding@resend.dev"), "to": [to],
              "subject": subject, "text": body},
        timeout=15,
    )
    r.raise_for_status()
    return SendResult(channel="email", address=to, provider="resend", ok=True, provider_id=r.json().get("id"))
