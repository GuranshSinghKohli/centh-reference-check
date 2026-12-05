"""Place one short Vapi test call to TEST_PHONE with a two-question script.

Usage: python scripts/smoke_vapi.py
The call uses the same payload builder as real reference calls. Writes nothing to the database;
the end-of-call report reaches the webhook and is ignored because no attempt matches it.
Set VAPI_CAPTURE_PAYLOADS=1 on the server to save that report under data/vapi_payloads/.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from app.channels.sms import test_phone  # noqa: E402
from app.doctor import FICTIONAL_PHONE  # noqa: E402
from app.urls import vapi_webhook_url  # noqa: E402
from app.voice.prompt import spoken_company_name  # noqa: E402
from app.voice.vapi import VapiError, build_call_payload, create_call  # noqa: E402

def prompt() -> str:
    return (
        f"You are an AI assistant placing a short test call for the {spoken_company_name()} reference check engine. "
        "Say that this is an automated, recorded test call. Then ask exactly two questions, one at a time:\n"
        "1. What is your name?\n"
        "2. What city are you in today?\n"
        "After the second answer, thank them and end the call."
    )


def opening() -> str:
    return f"Hi, this is an AI assistant from {spoken_company_name()}. This is a short recorded test call. Is now okay?"


def main() -> int:
    missing = [name for name in ("VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID", "VAPI_WEBHOOK_SECRET") if not os.getenv(name)]
    if missing:
        print(f"Missing in .env: {', '.join(missing)}")
        return 1
    to = test_phone()
    if FICTIONAL_PHONE.match(to):
        print(f"TEST_PHONE is {to}, a placeholder. Set it to your own phone in .env.")
        return 1
    payload = build_call_payload(system_prompt=prompt(), opening=opening(), metadata={"smoke_test": True}, max_duration_seconds=120)
    print(f"Calling TEST_PHONE {to}; end-of-call report goes to {vapi_webhook_url()}")
    try:
        call_id = create_call(payload)
    except VapiError as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"OK: call {call_id} queued. Answer your phone.")
    headers = {"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"}
    status = "queued"
    for _ in range(60):
        time.sleep(3)
        call = httpx.get(f"https://api.vapi.ai/call/{call_id}", headers=headers, timeout=10).json()
        if call.get("status") != status:
            status = call.get("status")
            print(f"  status: {status}")
        if status == "ended":
            print(f"Ended: {call.get('endedReason')}")
            transcript = (call.get("artifact") or {}).get("transcript") or call.get("transcript")
            if transcript:
                print(f"Transcript:\n{transcript}")
            return 0
    print("Still running after 3 minutes; check the Vapi dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
