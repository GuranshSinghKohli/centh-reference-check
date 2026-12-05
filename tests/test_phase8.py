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


# ---- 8.1 OpenAI ----

from types import SimpleNamespace  # noqa: E402

import httpx2  # noqa: E402
import openai  # noqa: E402
from sqlmodel import select  # noqa: E402

from app.db import get_session  # noqa: E402
from app.llm import ExtractedReference, ExtractedReferenceList  # noqa: E402
from app.models import Check, Event, Reference  # noqa: E402

MESSY_REPLY = (
    "hey! so my refs are dana cole she was my charge nurse at mercy general 2024-2025, "
    "cell 202 555 7311, and chris hale (coworker, same unit) 202.555.7411 thanks"
)
_REQUEST = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")


class FakeOpenAI:
    """Stands in for the OpenAI client. Each queued item is raised or returned in turn."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=outcome, refusal=None))])


def _llm_refs():
    return ExtractedReferenceList(
        references=[
            ExtractedReference(name="Dana Cole", phone="202 555 7311", relationship="charge nurse", is_supervisor=True, organization="Mercy General", claimed_from="2024", claimed_to="2025"),
            ExtractedReference(name="Chris Hale", phone="202.555.7411", relationship="coworker", organization="Mercy General", claimed_from="2024", claimed_to="2025"),
        ]
    )


@pytest.fixture
def with_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real-0000000000")

    def install(fake):
        monkeypatch.setattr("app.llm._client", lambda: fake)
        return fake

    return install


def _sunrise_check(session, candidate_id="CAN-1001"):
    from app.workflow import import_workbook

    import_workbook(session, "sunrise_staffing")
    return session.exec(select(Check).where(Check.client_id == "sunrise_staffing", Check.candidate_id == candidate_id)).one()


def _events(session, check_id, kind):
    return session.exec(select(Event).where(Event.check_id == check_id, Event.type == kind)).all()


def test_openai_client_uses_model_timeout_and_no_sdk_retries(monkeypatch):
    import app.llm as llm

    made = {}

    class Recorder(FakeOpenAI):
        def __init__(self, **kwargs):
            made.update(kwargs)
            super().__init__(_llm_refs())

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real-0000000000")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test-model")
    monkeypatch.setenv("OPENAI_TIMEOUT_SECONDS", "7")
    monkeypatch.setattr("openai.OpenAI", Recorder)
    client = llm._client()
    assert made["timeout"] == 7.0
    assert made["max_retries"] == 0
    llm.extract_references_llm(MESSY_REPLY)
    assert client is not None


def test_openai_requests_structured_output_with_the_configured_model(monkeypatch, with_openai):
    from app.llm import extract_references_llm

    monkeypatch.setenv("OPENAI_MODEL", "gpt-test-model")
    fake = with_openai(FakeOpenAI(_llm_refs()))
    result = extract_references_llm(MESSY_REPLY)
    assert [ref.name for ref in result.references] == ["Dana Cole", "Chris Hale"]
    assert fake.calls[0]["model"] == "gpt-test-model"
    assert fake.calls[0]["response_format"] is ExtractedReferenceList


def test_openai_failure_falls_back_to_rules_and_logs_an_event(with_openai):
    from app.workflow import handle_candidate_message

    fake = with_openai(FakeOpenAI(openai.APIConnectionError(request=_REQUEST), openai.APITimeoutError(request=_REQUEST)))
    with get_session() as session:
        check = _sunrise_check(session)
        attempts = check.collect_attempts
        handle_candidate_message(session, check.check_id, MESSY_REPLY)
        check = session.get(Check, check.check_id)
        assert len(fake.calls) == 2
        assert check.state == "awaiting_references"
        assert check.collect_attempts == attempts + 1
        fallback = _events(session, check.check_id, "llm_fallback")
        assert len(fallback) == 1
        assert fallback[0].payload["task"] == "reference_extraction"
        assert "APITimeoutError" in fallback[0].payload["error"]


def test_openai_transient_error_is_retried_once(with_openai):
    from app.workflow import handle_candidate_message

    fake = with_openai(FakeOpenAI(openai.APIConnectionError(request=_REQUEST), _llm_refs()))
    with get_session() as session:
        check = _sunrise_check(session)
        handle_candidate_message(session, check.check_id, MESSY_REPLY)
        assert len(fake.calls) == 2
        assert session.get(Check, check.check_id).state == "contacting_references"
        assert _events(session, check.check_id, "llm_fallback") == []


def test_openai_auth_error_is_not_retried(with_openai):
    from app.workflow import handle_candidate_message

    error = openai.AuthenticationError("bad key", response=httpx2.Response(401, request=_REQUEST), body=None)
    fake = with_openai(FakeOpenAI(error, _llm_refs()))
    with get_session() as session:
        check = _sunrise_check(session)
        handle_candidate_message(session, check.check_id, MESSY_REPLY)
        assert len(fake.calls) == 1
        assert len(_events(session, check.check_id, "llm_fallback")) == 1


def test_llm_phone_that_is_not_in_the_reply_is_dropped(with_openai):
    from app.workflow import handle_candidate_message

    invented = _llm_refs()
    invented.references[1].phone = "+1 202-555-9999"
    with_openai(FakeOpenAI(invented))
    with get_session() as session:
        check = _sunrise_check(session)
        handle_candidate_message(session, check.check_id, MESSY_REPLY)
        chris = session.exec(select(Reference).where(Reference.check_id == check.check_id, Reference.name == "Chris Hale")).one()
        assert chris.status == "rejected"
        assert session.get(Check, check.check_id).state == "awaiting_references"


# ---- 8.2 Twilio ----

import xml.etree.ElementTree as ET  # noqa: E402

TWILIO_FROM = "+12025550188"
TEST_PHONE = "+15555550199"


class FakeTwilio:
    instances = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.sent = []
        self.fail_with = None
        FakeTwilio.instances.append(self)
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        if FakeTwilio.fail_with is not None:
            raise FakeTwilio.fail_with
        self.sent.append(kwargs)
        return SimpleNamespace(sid="SM" + "0" * 32, status="queued")


@pytest.fixture
def live_twilio(monkeypatch):
    FakeTwilio.instances = []
    FakeTwilio.fail_with = None
    monkeypatch.setenv("MESSAGING_MODE", "live")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC" + "a" * 32)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "b" * 32)
    monkeypatch.setenv("TWILIO_FROM_NUMBER", TWILIO_FROM)
    monkeypatch.setattr("twilio.rest.Client", FakeTwilio)
    return FakeTwilio


def test_live_sms_goes_from_the_twilio_number_to_test_phone(live_twilio):
    from app.channels.sms import send_sms
    from app.models import Message

    with get_session() as session:
        message = send_sms(session, check_id="CHK-TEST0001", party="ref-1", intended_address="+1 202-555-7311", body="Hello")
        session.commit()
        client = live_twilio.instances[-1]
        assert client.args == ("AC" + "a" * 32, "b" * 32)
        assert client.kwargs["http_client"].timeout == 10
        assert client.sent == [{"to": TEST_PHONE, "from_": TWILIO_FROM, "body": "Hello"}]
        saved = session.get(Message, message.id)
        assert saved.address_sent_to == TEST_PHONE
        assert saved.intended_address == "+1 202-555-7311"
        assert saved.status == "sent"
        assert saved.provider_id == "SM" + "0" * 32


def test_live_sms_failure_is_recorded_not_raised(live_twilio):
    from twilio.base.exceptions import TwilioRestException

    from app.channels.sms import send_sms

    live_twilio.fail_with = TwilioRestException(400, "https://api.twilio.com", msg="unverified number", code=21608)
    with get_session() as session:
        message = send_sms(session, check_id="CHK-TEST0001", party="candidate", intended_address="+1 202-555-0101", body="Hello")
        session.commit()
        assert message.status == "failed"
        failed = _events(session, "CHK-TEST0001", "sms_failed")
        assert len(failed) == 1
        assert "21608" in failed[0].payload["error"]


def test_simulated_sms_never_builds_a_twilio_client(monkeypatch):
    from app.channels.sms import send_sms

    monkeypatch.setattr("twilio.rest.Client", lambda *a, **k: pytest.fail("Twilio client built in simulated mode"))
    with get_session() as session:
        message = send_sms(session, check_id="CHK-TEST0001", party="candidate", intended_address=None, body="Hello")
        assert message.status == "simulated"


def _assert_empty_twiml(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/xml")
    root = ET.fromstring(response.content)
    assert root.tag == "Response"
    assert list(root) == []


def test_twilio_webhook_returns_empty_twiml(live_twilio, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr("app.web.RequestValidator", lambda token: SimpleNamespace(validate=lambda *a: True))
    with get_session() as session:
        _sunrise_check(session, "CAN-1002")
    with TestClient(app) as client:
        headers = {"X-Twilio-Signature": "ok"}
        _assert_empty_twiml(client.post("/webhooks/twilio/sms", data={"From": "+12025550101", "Body": "hi"}, headers=headers))
        _assert_empty_twiml(client.post("/webhooks/twilio/sms", data={"From": "+13125550000", "Body": "who is this"}, headers=headers))


def test_startup_banner_shows_the_webhook_urls(monkeypatch):
    from app.main import startup_banner

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://abc123.ngrok-free.app/")
    text = "\n".join(startup_banner())
    assert "https://abc123.ngrok-free.app/webhooks/twilio/sms" in text
    assert "https://abc123.ngrok-free.app/webhooks/vapi" in text
