import os
import tempfile
from pathlib import Path

# app.main loads .env without overriding, so every documented setting is pinned to its .env.example value first;
# a developer's real keys and tweaks never reach a test. The lines below then override what tests need.
for _line in (Path(__file__).resolve().parent.parent / ".env.example").read_text().splitlines():
    if _line.strip() and not _line.lstrip().startswith("#") and "=" in _line:
        _key, _, _value = _line.partition("=")
        os.environ[_key.strip()] = _value.strip()

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["MESSAGING_MODE"] = "simulated"
os.environ["REFCHECK_NOW"] = "2026-12-09T15:00:00+00:00"
os.environ["NUDGE_AFTER_SECONDS"] = "1000000"
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["TEST_PHONE"] = "+15555550199"
os.environ["TEST_EMAIL"] = "refcheck-test@example.com"
os.environ["OPENAI_API_KEY"] = ""
os.environ["VAPI_CAPTURE_PAYLOADS"] = "0"
os.environ["VAPI_PAYLOADS_DIR"] = tempfile.mkdtemp(prefix="vapi-payloads-")
os.environ["RETRY_DELAY_SECONDS"] = ""
os.environ["DEMO_IGNORE_CALL_WINDOW"] = "0"
os.environ["SPOKEN_COMPANY_NAME"] = ""
os.environ["SHOW_ROUTING_CODES"] = ""
os.environ["VAPI_VOICEMAIL_DETECTION"] = ""
os.environ["FRONTEND_ORIGIN"] = ""
os.environ["MOCK_ATS_URL"] = ""
os.environ["MOCK_ATS_STORE"] = str(Path(tempfile.mkdtemp(prefix="mock-ats-")) / "ats_updates.json")
os.environ["DESK_URL"] = ""
for _name in ("VAPI_WAIT_SECONDS", "VAPI_NO_PUNCTUATION_WAIT_SECONDS", "VAPI_SMART_ENDPOINTING", "VAPI_LIVEKIT_WAIT_FUNCTION"):
    os.environ[_name] = ""

import pytest

from app.db import init_db, reset_db


@pytest.fixture(autouse=True)
def fresh_database(monkeypatch):
    reset_db()
    init_db()

    class _Response:
        def raise_for_status(self):
            return None

    monkeypatch.setattr("app.ats.httpx.post", lambda *args, **kwargs: _Response())
    yield
    reset_db()
