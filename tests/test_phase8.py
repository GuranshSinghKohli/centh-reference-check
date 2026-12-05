import json

import httpx
import pytest

from app.doctor import FAIL, OK, config_report, live_report, run

LIVE_ENV = {
    "MESSAGING_MODE": "live",
    "TEST_PHONE": "+12025551234",
    "OPENAI_API_KEY": "sk-test-abcdefghijklmnopqrstuvwxyz",
    "OPENAI_MODEL": "gpt-4o-mini",
    "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
    "TWILIO_AUTH_TOKEN": "b" * 32,
    "TWILIO_FROM_NUMBER": "+12025550188",
    "VAPI_API_KEY": "11111111-2222-3333-4444-555555555555",
    "VAPI_PHONE_NUMBER_ID": "66666666-7777-8888-9999-000000000000",
    "VAPI_WEBHOOK_SECRET": "a-long-shared-secret",
    "PUBLIC_BASE_URL": "https://abc123.ngrok-free.app",
}
SECRETS = ["OPENAI_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID", "VAPI_WEBHOOK_SECRET"]


def _status(lines, item):
    matches = [line for line in lines if line.item == item]
    assert matches, item
    return matches[0]


def _no_network(*args, **kwargs):
    raise AssertionError("doctor made a network call")


def test_doctor_reports_missing_live_vars():
    lines = config_report({"MESSAGING_MODE": "live", "TEST_PHONE": "+15555550199"})
    for name in ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID", "VAPI_WEBHOOK_SECRET", "PUBLIC_BASE_URL"]:
        line = _status(lines, name)
        assert line.status == FAIL, name
        assert "missing" in line.detail
    assert _status(lines, "TEST_PHONE").status == FAIL
    assert _status(lines, "OPENAI_API_KEY").status != FAIL
    text, code = run({"MESSAGING_MODE": "live", "TEST_PHONE": "+15555550199"}, live=False, get=_no_network)
    assert code == 1


def test_doctor_flags_malformed_values():
    env = {**LIVE_ENV, "TWILIO_ACCOUNT_SID": "SK123", "VAPI_API_KEY": "not-a-uuid", "PUBLIC_BASE_URL": "http://localhost:8000", "VAPI_WEBHOOK_SECRET": "short"}
    lines = config_report(env)
    for name in ["TWILIO_ACCOUNT_SID", "VAPI_API_KEY", "PUBLIC_BASE_URL", "VAPI_WEBHOOK_SECRET"]:
        assert _status(lines, name).status == FAIL, name


def test_doctor_in_simulated_mode_does_not_require_live_vars():
    text, code = run({"MESSAGING_MODE": "simulated"}, get=_no_network)
    assert code == 0, text
    assert "Twilio" in text and "Vapi" in text


def test_doctor_never_prints_secrets_and_shows_webhook_urls():
    lines = config_report(LIVE_ENV)
    assert all(line.status != FAIL for line in lines)
    text, _ = run(LIVE_ENV, live=False)
    for name in SECRETS:
        assert LIVE_ENV[name] not in text, name
    assert "https://abc123.ngrok-free.app/webhooks/twilio/sms" in text
    assert "https://abc123.ngrok-free.app/webhooks/vapi" in text


def _fake_get(responses):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        for prefix, (status, body) in responses.items():
            if url.startswith(prefix):
                return httpx.Response(status, json=body, request=httpx.Request("GET", url))
        raise httpx.ConnectError("no route", request=httpx.Request("GET", url))

    return get, calls


def test_doctor_live_checks_report_ok_and_fail_without_leaking_keys():
    get, calls = _fake_get(
        {
            "https://api.openai.com/v1/models/gpt-4o-mini": (401, {"error": {"message": "Incorrect API key"}}),
            "https://api.twilio.com/2010-04-01/Accounts/AC" + "a" * 32 + "/IncomingPhoneNumbers.json": (
                200,
                {"incoming_phone_numbers": [{"sms_url": "https://abc123.ngrok-free.app/webhooks/twilio/sms"}]},
            ),
            "https://api.twilio.com/2010-04-01/Accounts/AC" + "a" * 32 + "/OutgoingCallerIds.json": (200, {"outgoing_caller_ids": [{}]}),
            "https://api.twilio.com/2010-04-01/Accounts/AC" + "a" * 32 + ".json": (200, {"status": "active", "type": "Trial"}),
            "https://api.vapi.ai/phone-number/": (200, {"number": "+12025550188", "provider": "twilio"}),
        }
    )
    lines = live_report(LIVE_ENV, get)
    assert _status(lines, "GET model gpt-4o-mini").status == FAIL
    assert "401" in _status(lines, "GET model gpt-4o-mini").detail
    assert _status(lines, "GET account").status == OK
    assert _status(lines, "number SMS webhook").status == OK
    assert _status(lines, "TEST_PHONE verified (trial)").status == OK
    assert _status(lines, "GET phone number").status == OK
    health = _status(lines, "GET /healthz")
    assert health.status == FAIL and "ConnectError" in health.detail
    assert all(kwargs.get("timeout") for _, kwargs in calls)
    text = "\n".join(f"{line.item} {line.detail}" for line in lines)
    for name in SECRETS:
        assert LIVE_ENV[name] not in text, name


def test_doctor_flags_a_twilio_number_pointing_at_the_wrong_webhook():
    get, _ = _fake_get(
        {
            "https://api.twilio.com/2010-04-01/Accounts/AC" + "a" * 32 + "/IncomingPhoneNumbers.json": (200, {"incoming_phone_numbers": [{"sms_url": "https://demo.twilio.com/welcome/sms/reply"}]}),
            "https://api.twilio.com/2010-04-01/Accounts/AC" + "a" * 32 + ".json": (200, {"status": "active", "type": "Full"}),
        }
    )
    line = _status(live_report(LIVE_ENV, get), "number SMS webhook")
    assert line.status == FAIL
    assert "expected https://abc123.ngrok-free.app/webhooks/twilio/sms" in line.detail


def test_healthz_route():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"ok": True}
