"""Send one SMS from TWILIO_FROM_NUMBER to TEST_PHONE and report its delivery status.

Usage: python scripts/smoke_twilio.py ["message text"]
Writes nothing to the database.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from app.channels.sms import _twilio_send, test_phone, twilio_client  # noqa: E402
from app.doctor import FICTIONAL_PHONE  # noqa: E402
from app.urls import twilio_sms_webhook_url  # noqa: E402

FINAL = {"delivered", "undelivered", "failed", "received"}


def main(argv: list[str]) -> int:
    missing = [name for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER") if not os.getenv(name)]
    if missing:
        print(f"Missing in .env: {', '.join(missing)}")
        return 1
    to = test_phone()
    if FICTIONAL_PHONE.match(to):
        print(f"TEST_PHONE is {to}, a placeholder. Set it to your own verified phone in .env.")
        return 1
    body = argv[0] if argv else "Centh reference check: Twilio smoke test. Reply anything to test the inbound webhook."
    print(f"From {os.environ['TWILIO_FROM_NUMBER']} to TEST_PHONE {to}")
    try:
        sid = _twilio_send(to, body)
    except Exception as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}")
        return 1
    print(f"OK: queued {sid}")
    status = "queued"
    for _ in range(10):
        time.sleep(2)
        message = twilio_client().messages(sid).fetch()
        status = message.status
        if status in FINAL:
            break
    if status in {"undelivered", "failed"}:
        print(f"FAIL: status {status}, error {message.error_code}: {message.error_message}")
        return 1
    print(f"Status: {status}. A reply will be posted to {twilio_sms_webhook_url()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
