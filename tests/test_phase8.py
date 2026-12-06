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


# ---- 8.3 Vapi ----

from pathlib import Path  # noqa: E402

from app.models import CallAttempt, ReferenceAssessment  # noqa: E402

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "vapi_end_of_call.json").read_text())
CALL_ID = FIXTURE["message"]["call"]["id"]


class FakeVapiHTTP:
    def __init__(self, status=201, body=None):
        self.status = status
        self.body = body if body is not None else {"id": CALL_ID, "status": "queued"}
        self.calls = []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        request = httpx.Request("POST", url)
        return httpx.Response(self.status, json=self.body, request=request)


@pytest.fixture
def live_vapi(monkeypatch, live_twilio):
    monkeypatch.setenv("VAPI_API_KEY", "11111111-2222-3333-4444-555555555555")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "66666666-7777-8888-9999-000000000000")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "a-long-shared-secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://abc123.ngrok-free.app")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")

    def install(fake):
        monkeypatch.setattr("app.voice.vapi.httpx.post", fake)
        return fake

    return install


def _scheduled_reference(session):
    from app.client_config import load_client
    from app.samples import sample_reply
    from app.workflow import handle_candidate_message, handle_reference_message

    check = _sunrise_check(session)
    handle_candidate_message(session, check.check_id, sample_reply(load_client("sunrise_staffing"), "CAN-1001"))
    for other in session.exec(select(Reference).where(Reference.check_id == check.check_id, Reference.status == "contacted")).all():
        handle_reference_message(session, other.ref_id, "I'm free now")
    ref = session.exec(select(Reference).where(Reference.check_id == check.check_id, Reference.name == "Dana Cole")).one()
    check = session.get(Check, check.check_id)
    assert check.state == "scheduled" and ref.status == "scheduled"
    fields = ["ref_id", "claimed_title", "claimed_from", "claimed_to", "organization"]
    return SimpleNamespace(check_id=check.check_id), SimpleNamespace(**{name: getattr(ref, name) for name in fields})


def test_place_call_payload_shape(live_vapi):
    from app.workflow import start_call

    http = live_vapi(FakeVapiHTTP())
    with get_session() as session:
        check, ref = _scheduled_reference(session)
        attempt = start_call(session, ref.ref_id, force=True)
        assert attempt.vapi_call_id == CALL_ID
        assert attempt.status == "in_progress"
    sent = http.calls[0]
    assert sent["url"] == "https://api.vapi.ai/call"
    assert sent["headers"]["Authorization"] == "Bearer 11111111-2222-3333-4444-555555555555"
    assert sent["timeout"]
    body = sent["json"]
    assert body["phoneNumberId"] == "66666666-7777-8888-9999-000000000000"
    assert body["customer"] == {"number": TEST_PHONE}
    assistant = body["assistant"]
    assert assistant["firstMessage"].startswith("Hi, may I speak with Dana")
    assert assistant["model"]["provider"] == "openai"
    assert assistant["model"]["model"] == "gpt-4o-mini"
    system = assistant["model"]["messages"][0]
    assert system["role"] == "system"
    assert "When did you work together?" in system["content"]
    for claimed in [ref.claimed_title, ref.claimed_from, ref.claimed_to, ref.organization]:
        assert claimed not in system["content"]
    assert assistant["server"] == {"url": "https://abc123.ngrok-free.app/webhooks/vapi", "secret": "a-long-shared-secret"}
    assert assistant["serverMessages"] == ["end-of-call-report"]
    assert assistant["metadata"]["attempt_id"] == attempt.id
    assert assistant["maxDurationSeconds"] > 0
    assert "+1 202-555" not in json.dumps(body)


def test_vapi_error_records_a_failed_attempt_and_schedules_a_retry(live_vapi):
    from app.clock import now
    from app.workflow import start_call

    live_vapi(FakeVapiHTTP(status=400, body={"message": ["assistant.voice.provider must be one of ..."], "error": "Bad Request"}))
    with get_session() as session:
        check, ref = _scheduled_reference(session)
        attempt = start_call(session, ref.ref_id, force=True)
        assert attempt.status == "failed"
        assert "400" in attempt.ended_reason and "assistant.voice.provider" in attempt.ended_reason
        ref = session.get(Reference, ref.ref_id)
        assert ref.status == "scheduled"
        assert ref.scheduled_at > now()
        assert session.get(Check, check.check_id).state == "scheduled"
        assert len(_events(session, check.check_id, "vapi_error")) == 1
        assert start_call(session, ref.ref_id) is None


def _post_vapi(payload):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        return client.post("/webhooks/vapi", json=payload, headers={"X-Vapi-Secret": "a-long-shared-secret"})


def _mock_interview_llm(monkeypatch):
    from app.llm import FindingDraft, InterviewExtract, QuoteRef

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real-0000000000")
    monkeypatch.setattr("app.llm._client", lambda: pytest.fail("real OpenAI client built"))
    monkeypatch.setattr("app.llm.redact_with_llm", lambda transcript: [])
    monkeypatch.setattr("app.llm.draft_narrative_llm", lambda packet: "Narrative.")
    extract = InterviewExtract(
        recalled_title="registered nurse",
        recalled_from="2024-02",
        recalled_to="2025-11",
        relationship_confirmed=True,
        supervisor_confirmed=True,
        would_rehire="yes",
        concrete_examples=[QuoteRef(quote="She caught a medication error on a night shift once.", t_seconds=35.68)],
        findings=[FindingDraft(claim="Would rehire", quote="Yes, without hesitation.", t_seconds=35.68, sentiment="positive")],
    )
    seen = {}

    def fake_extract(transcript, question_ids):
        seen["transcript"] = transcript
        return extract

    monkeypatch.setattr("app.llm.extract_interview_llm", fake_extract)
    return seen


def test_webhook_parses_the_recorded_end_of_call_report(live_vapi, monkeypatch):
    from app.workflow import start_call

    live_vapi(FakeVapiHTTP())
    seen = _mock_interview_llm(monkeypatch)
    with get_session() as session:
        check, ref = _scheduled_reference(session)
        attempt_id = start_call(session, ref.ref_id, force=True).id
    response = _post_vapi(FIXTURE)
    assert response.status_code == 200
    with get_session() as session:
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt.status == "completed"
        assert attempt.ended_reason == "completed"
        lines = attempt.transcript
        assert lines[0] == {"t_seconds": 0.78, "speaker": "agent", "text": FIXTURE["message"]["artifact"]["messages"][1]["message"]}
        assert {line["speaker"] for line in lines} == {"agent", "reference"}
        assert len(lines) == 11
        assert all(isinstance(line["t_seconds"], float) for line in lines)
        assert seen["transcript"] == lines
        assert session.get(Reference, ref.ref_id).status == "completed"
        assert session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == ref.ref_id)).first() is not None


@pytest.mark.parametrize("ended_reason", ["customer-did-not-answer", "voicemail", "customer-busy"])
def test_no_answer_or_voicemail_schedules_a_retry(live_vapi, monkeypatch, ended_reason):
    from app.clock import now
    from app.workflow import start_call

    live_vapi(FakeVapiHTTP())
    _mock_interview_llm(monkeypatch)
    payload = json.loads(json.dumps(FIXTURE))
    payload["message"]["endedReason"] = ended_reason
    if ended_reason == "voicemail":
        payload["message"]["artifact"]["messages"] = payload["message"]["artifact"]["messages"][:2]
    else:
        payload["message"]["artifact"]["messages"] = []
    with get_session() as session:
        check, ref = _scheduled_reference(session)
        attempt_id = start_call(session, ref.ref_id, force=True).id
    assert _post_vapi(payload).status_code == 200
    with get_session() as session:
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt.status == "failed"
        assert attempt.ended_reason == ("voicemail" if ended_reason == "voicemail" else "no_answer")
        ref = session.get(Reference, ref.ref_id)
        assert ref.status == "scheduled"
        assert ref.scheduled_at > now()
        assert session.get(Check, check.check_id).state == "scheduled"
        assert _events(session, check.check_id, "call_not_completed")[0].payload["vapi_ended_reason"] == ended_reason


def test_second_no_answer_marks_the_reference_unreachable(live_vapi, monkeypatch):
    from app.workflow import start_call

    live_vapi(FakeVapiHTTP())
    _mock_interview_llm(monkeypatch)
    payload = json.loads(json.dumps(FIXTURE))
    payload["message"]["endedReason"] = "customer-did-not-answer"
    payload["message"]["artifact"]["messages"] = []
    with get_session() as session:
        check, ref = _scheduled_reference(session)
        for _ in range(2):
            start_call(session, ref.ref_id, force=True)
            _post_vapi(payload)
            session.expire_all()
        assert session.get(Reference, ref.ref_id).status == "unreachable"


@pytest.mark.parametrize("kind", ["status-update", "transcript", "conversation-update", "speech-update", "hang"])
def test_other_vapi_messages_are_ignored_with_200(live_vapi, kind):
    response = _post_vapi({"message": {"type": kind, "call": {"id": CALL_ID}, "status": "in-progress"}})
    assert response.status_code == 200
    with get_session() as session:
        assert session.exec(select(CallAttempt)).all() == []


def test_interview_llm_failure_keeps_the_transcript_and_goes_to_review(live_vapi, monkeypatch, with_openai):
    from app.workflow import start_call

    live_vapi(FakeVapiHTTP())
    with_openai(FakeOpenAI(openai.APIConnectionError(request=_REQUEST), openai.APIConnectionError(request=_REQUEST)))
    with get_session() as session:
        check, ref = _scheduled_reference(session)
        attempt_id = start_call(session, ref.ref_id, force=True).id
    _post_vapi(FIXTURE)
    with get_session() as session:
        attempt = session.get(CallAttempt, attempt_id)
        assert attempt.ended_reason == "llm_unavailable"
        assert len(attempt.transcript) == 11
        check = session.get(Check, check.check_id)
        assert check.state == "needs_review"
        assert _events(session, check.check_id, "llm_fallback")[0].payload["task"] == "interview_extraction"


# ---- live-run safety: every SMS and call reaches one phone ----


def test_import_can_start_a_single_selected_check():
    from app.models import Candidate
    from app.workflow import import_workbook

    with get_session() as session:
        summary = import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        assert summary["checks_started"] == 1
        assert [check.candidate_id for check in session.exec(select(Check)).all()] == ["CAN-1001"]
        assert session.get(Candidate, "CAN-1006") is not None


def test_dashboard_import_in_live_mode_loads_candidates_without_texting(live_twilio):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.models import Candidate

    with TestClient(app) as client:
        response = client.post("/clients/sunrise_staffing/import", follow_redirects=False)
    assert response.status_code == 303
    assert "live" in response.headers["location"].lower()
    with get_session() as session:
        assert session.exec(select(Check)).all() == []
        assert session.get(Candidate, "CAN-1001") is not None
    assert all(client.sent == [] for client in live_twilio.instances)


def test_live_calls_to_the_shared_phone_are_placed_one_at_a_time(live_vapi, monkeypatch):
    from datetime import timedelta

    from app.clock import now
    from app.workflow import run_due

    http = live_vapi(FakeVapiHTTP())
    _mock_interview_llm(monkeypatch)
    with get_session() as session:
        check, _ = _scheduled_reference(session)
        for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all():
            ref.scheduled_at = now() - timedelta(minutes=1)
            session.add(ref)
        session.commit()
        run_due(session)
        assert len(http.calls) == 1
        run_due(session)
        assert len(http.calls) == 1
    _post_vapi(FIXTURE)
    http.body = {"id": "second-call-id"}
    with get_session() as session:
        run_due(session)
        assert len(http.calls) == 2


def test_desk_can_place_a_live_call_now_outside_the_window(live_vapi):
    from fastapi.testclient import TestClient

    from app.main import app

    http = live_vapi(FakeVapiHTTP())
    with get_session() as session:
        check, ref = _scheduled_reference(session)
    with TestClient(app) as client:
        page = client.get(f"/checks/{check.check_id}")
        assert f"/references/{ref.ref_id}/call" in page.text
        response = client.post(f"/references/{ref.ref_id}/call", follow_redirects=False)
    assert response.status_code == 303
    assert len(http.calls) == 1
    with get_session() as session:
        assert session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id)).one().vapi_call_id == CALL_ID


def test_desk_live_call_button_is_refused_in_simulated_mode(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr("app.voice.vapi.httpx.post", lambda *a, **k: pytest.fail("Vapi called in simulated mode"))
    with get_session() as session:
        check, ref = _scheduled_reference(session)
    with TestClient(app) as client:
        assert f"/references/{ref.ref_id}/call" not in client.get(f"/checks/{check.check_id}").text
        response = client.post(f"/references/{ref.ref_id}/call", follow_redirects=False)
    assert response.status_code == 303
    assert "live" in response.headers["location"].lower()
    with get_session() as session:
        assert session.exec(select(CallAttempt)).all() == []


def test_demo_script_stays_simulated_when_env_is_live(tmp_path):
    import os
    import sqlite3
    import subprocess
    import sys

    from tests.test_isolation import OFFLINE_DEMO

    root = Path(__file__).resolve().parent.parent
    env = {
        **os.environ,
        "MESSAGING_MODE": "live",
        "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
        "TWILIO_AUTH_TOKEN": "b" * 32,
        "TWILIO_FROM_NUMBER": "+12025550188",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'live.db'}",
        "DEMO_DATABASE": str(tmp_path / "demo.db"),
    }
    result = subprocess.run([sys.executable, "-c", OFFLINE_DEMO], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "live.db").exists()
    statuses = {row[0] for row in sqlite3.connect(tmp_path / "demo.db").execute("select distinct status from messages where direction = 'outbound'")}
    assert statuses == {"simulated"}
