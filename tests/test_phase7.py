import re

import pytest
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.models import Candidate, Check, Message, Reference
from app.samples import sample_reply
from app.states import transition
from app.workflow import cancel_check, handle_candidate_message, handle_inbound_sms, import_workbook

TEST_PHONE = "+15555550199"
TEST_EMAIL = "refcheck-test@example.com"


def check_for(session, client_id, candidate_id):
    rows = session.exec(
        select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)
    ).all()
    assert len(rows) == 1
    return rows[0]


def refs_for(session, check_id):
    return session.exec(select(Reference).where(Reference.check_id == check_id)).all()


def test_reply_without_a_code_reaches_the_candidate_on_that_phone():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        reply = sample_reply(config, "CAN-1002")
        assert "check:" not in reply
        handle_inbound_sms(session, "+1 202-555-0101", reply)
        assert check_for(session, "sunrise_staffing", "CAN-1002").state == "contacting_references"
        assert check_for(session, "sunrise_staffing", "CAN-1001").state == "awaiting_references"


def test_reply_on_a_shared_phone_asks_which_reference_until_only_one_is_waiting():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1001")
        handle_candidate_message(session, check.check_id, sample_reply(config, "CAN-1001"))
        first, second = sorted(refs_for(session, check.check_id), key=lambda ref: ref.name != "Dana Cole")
        assert first.status == second.status == "contacted"

        handle_inbound_sms(session, TEST_PHONE, "I'm free now")
        assert session.get(Reference, first.ref_id).status == "contacted"
        assert session.get(Reference, second.ref_id).status == "contacted"

        handle_inbound_sms(session, TEST_PHONE, f"{second.name.split()[0]} here, I'm free now")
        assert session.get(Reference, second.ref_id).status == "scheduled"
        assert session.get(Reference, first.ref_id).status == "contacted"

        handle_inbound_sms(session, TEST_PHONE, "I'm free now")
        assert session.get(Reference, first.ref_id).status == "scheduled"


def test_check_and_ref_codes_still_override_the_most_recent_conversation():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1001")
        handle_candidate_message(session, check.check_id, sample_reply(config, "CAN-1001"))
        dana = next(ref for ref in refs_for(session, check.check_id) if ref.name == "Dana Cole")
        chris = next(ref for ref in refs_for(session, check.check_id) if ref.name == "Chris Hale")

        handle_inbound_sms(session, TEST_PHONE, f"Wednesday at 10:00 ref:{dana.ref_id}")
        assert session.get(Reference, dana.ref_id).status == "scheduled"
        assert session.get(Reference, chris.ref_id).status == "contacted"

        other = check_for(session, "sunrise_staffing", "CAN-1003")
        handle_inbound_sms(session, TEST_PHONE, f"check:{other.check_id}\n" + sample_reply(config, "CAN-1003"))
        assert check_for(session, "sunrise_staffing", "CAN-1003").state == "contacting_references"
        assert session.get(Reference, chris.ref_id).status == "contacted"


def test_checks_get_unique_ids_and_a_second_active_check_is_rejected():
    from app.workflow import DuplicateActiveCheck, start_check

    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        first = check_for(session, "sunrise_staffing", "CAN-1001")
        assert re.fullmatch(r"CHK-[0-9A-F]{8}", first.check_id)
        with pytest.raises(DuplicateActiveCheck):
            start_check(session, "sunrise_staffing", "CAN-1001")
        other_client = start_check(session, "metro_health_vms", "CAN-1001")
        assert other_client.check_id != first.check_id
        import_workbook(session, "sunrise_staffing")
        assert check_for(session, "sunrise_staffing", "CAN-1001").check_id == first.check_id


def test_a_new_check_is_allowed_after_cancelled_or_failed():
    from app.workflow import start_check

    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        cancelled = check_for(session, "sunrise_staffing", "CAN-1001")
        cancel_check(session, cancelled.check_id)

        retry = start_check(session, "sunrise_staffing", "CAN-1001")
        assert retry.check_id != cancelled.check_id
        assert retry.state == "awaiting_references"
        transition(session, retry, "failed", "test")
        session.commit()

        third = start_check(session, "sunrise_staffing", "CAN-1001")
        rows = session.exec(
            select(Check).where(Check.client_id == "sunrise_staffing", Check.candidate_id == "CAN-1001")
        ).all()
        assert {row.check_id for row in rows} == {cancelled.check_id, retry.check_id, third.check_id}
        assert [row.state for row in rows if row.check_id == third.check_id] == ["awaiting_references"]


def _outbound_to(session, check_id, party):
    return [
        message
        for message in session.exec(select(Message).where(Message.check_id == check_id)).all()
        if message.direction == "outbound" and message.party == party
    ]


def test_missing_time_zone_is_inferred_and_the_first_message_asks_to_confirm():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1006")
        first = _outbound_to(session, check.check_id, "candidate")[0]
        assert "time zone" in first.body.lower()
        assert "eastern" in first.body.lower()
        assert session.get(Candidate, "CAN-1006").time_zone == "America/New_York"
        assert "time_zone_inferred" in check.flags

        complete = check_for(session, "sunrise_staffing", "CAN-1001")
        assert "time zone" not in _outbound_to(session, complete.check_id, "candidate")[0].body.lower()


def test_candidate_reply_saves_their_time_zone():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1006")
        attempts = check.collect_attempts
        handle_candidate_message(session, check.check_id, "I'm on Central time")
        assert session.get(Candidate, "CAN-1006").time_zone == "America/Chicago"
        check = session.get(Check, check.check_id)
        assert "time_zone_inferred" not in check.flags
        assert check.collect_attempts == attempts
        assert "central" in _outbound_to(session, check.check_id, "candidate")[-1].body.lower()

        import_workbook(session, "sunrise_staffing")
        assert session.get(Candidate, "CAN-1006").time_zone == "America/Chicago"


def test_time_zone_is_flagged_when_it_cannot_be_inferred():
    from app.workflow import start_check

    with get_session() as session:
        session.add(
            Candidate(
                candidate_id="CAN-9001",
                first_name="Robin",
                last_name="Vale",
                phone="+1 555-555-0100",
                role="Registered Nurse",
                hiring_stage="Selected",
                time_zone=None,
                import_issues=["missing_time_zone"],
            )
        )
        session.commit()
        check = start_check(session, "sunrise_staffing", "CAN-9001")
        assert "time_zone_unknown" in check.flags
        assert session.get(Candidate, "CAN-9001").time_zone is None
        assert "time zone" in _outbound_to(session, check.check_id, "candidate")[0].body.lower()


def test_candidate_without_phone_is_contacted_by_email():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        candidate = session.get(Candidate, "CAN-1010")
        assert not candidate.phone and candidate.email
        check = check_for(session, "sunrise_staffing", "CAN-1010")
        assert check.state == "awaiting_references"
        first = _outbound_to(session, check.check_id, "candidate")[0]
        assert first.channel == "email"
        assert first.intended_address == candidate.email
        assert first.address_sent_to == TEST_EMAIL

        handle_candidate_message(session, check.check_id, sample_reply(config, "CAN-1010"))
        assert session.get(Check, check.check_id).state == "contacting_references"
        assert {m.channel for m in _outbound_to(session, check.check_id, "candidate")} == {"email"}
        assert all(ref.status == "contacted" for ref in refs_for(session, check.check_id))


def test_reference_without_phone_is_still_rejected():
    config = load_client("sunrise_staffing")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check = check_for(session, "sunrise_staffing", "CAN-1001")
        lines = sample_reply(config, "CAN-1001").splitlines()
        cells = lines[0].split(" | ")
        cells[6] = ""
        lines[0] = " | ".join(cells)
        handle_candidate_message(session, check.check_id, "\n".join(lines))

        no_phone = [ref for ref in refs_for(session, check.check_id) if ref.name == "Dana Cole"]
        assert len(no_phone) == 1
        assert no_phone[0].status == "rejected"
        assert session.get(Check, check.check_id).state == "awaiting_references"
        assert not [m for m in _outbound_to(session, check.check_id, no_phone[0].ref_id)]


@pytest.fixture
def web_client(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-token")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://desk.example.test")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "vapi-secret")
    monkeypatch.setattr("app.channels.sms._twilio_send", lambda to_number, body: None)
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
    with TestClient(app) as client:
        yield client


class _Validator:
    calls = []

    def __init__(self, token, result):
        self.token = token
        self.result = result

    def validate(self, uri, params, signature):
        self.calls.append((self.token, uri, params, signature))
        return self.result


def _mock_validator(monkeypatch, result):
    _Validator.calls = []
    monkeypatch.setattr("app.web.RequestValidator", lambda token: _Validator(token, result))


def test_twilio_webhook_without_signature_is_rejected_in_live_mode(web_client, monkeypatch):
    monkeypatch.setenv("MESSAGING_MODE", "live")
    _mock_validator(monkeypatch, True)
    response = web_client.post("/webhooks/twilio/sms", data={"From": "+12025550101", "Body": "hi"})
    assert response.status_code == 403
    assert _Validator.calls == []


def test_twilio_webhook_with_invalid_signature_is_rejected(web_client, monkeypatch):
    monkeypatch.setenv("MESSAGING_MODE", "live")
    _mock_validator(monkeypatch, False)
    response = web_client.post(
        "/webhooks/twilio/sms",
        data={"From": "+12025550101", "Body": "hi"},
        headers={"X-Twilio-Signature": "forged"},
    )
    assert response.status_code == 403
    assert len(_Validator.calls) == 1


def test_twilio_webhook_with_valid_signature_is_accepted(web_client, monkeypatch):
    monkeypatch.setenv("MESSAGING_MODE", "live")
    _mock_validator(monkeypatch, True)
    config = load_client("sunrise_staffing")
    reply = sample_reply(config, "CAN-1002")
    response = web_client.post(
        "/webhooks/twilio/sms",
        data={"From": "+12025550101", "Body": reply},
        headers={"X-Twilio-Signature": "good"},
    )
    assert response.status_code == 200
    token, uri, params, signature = _Validator.calls[0]
    assert token == "test-token"
    assert uri == "https://desk.example.test/webhooks/twilio/sms"
    assert params == {"From": "+12025550101", "Body": reply}
    assert signature == "good"
    with get_session() as session:
        assert check_for(session, "sunrise_staffing", "CAN-1002").state == "contacting_references"


def test_twilio_webhook_skips_signature_in_simulated_mode(web_client):
    response = web_client.post("/webhooks/twilio/sms", data={"From": "+12025550101", "Body": "hi"})
    assert response.status_code == 200


def test_vapi_webhook_requires_the_shared_secret(web_client):
    payload = {"message": {"type": "status-update"}}
    assert web_client.post("/webhooks/vapi", json=payload).status_code == 403
    assert web_client.post("/webhooks/vapi", json=payload, headers={"X-Vapi-Secret": "wrong"}).status_code == 403
    assert web_client.post("/webhooks/vapi", json=payload, headers={"X-Vapi-Secret": "vapi-secret"}).status_code == 200


def test_vapi_webhook_is_closed_when_no_secret_is_configured(web_client, monkeypatch):
    monkeypatch.delenv("VAPI_WEBHOOK_SECRET")
    response = web_client.post("/webhooks/vapi", json={"message": {"type": "status-update"}}, headers={"X-Vapi-Secret": ""})
    assert response.status_code == 403


def test_vapi_calls_carry_the_webhook_secret(monkeypatch):
    from app.voice.vapi import place_call

    sent = {}

    class _Response:
        status_code = 201
        text = ""

        def raise_for_status(self):
            return None

        def json(self):
            return {"id": "call-1"}

    def fake_post(url, headers, json, timeout):
        sent.update(json)
        return _Response()

    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-1")
    monkeypatch.setenv("VAPI_API_KEY", "key-1")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "vapi-secret")
    monkeypatch.setattr("app.voice.vapi.httpx.post", fake_post)
    place_call(config=load_client("sunrise_staffing"), candidate_name="Jordan Lee", reference_name="Dana Cole", attempt_id=1)
    assert sent["assistant"]["server"]["secret"] == "vapi-secret"


@pytest.mark.parametrize(
    "entry",
    [
        {"t_seconds": "soon", "speaker": "agent", "text": "Hello"},
        {"t_seconds": 1.0, "speaker": "agent"},
        {"t_seconds": 1.0, "speaker": None, "text": "Hello"},
        {"t_seconds": 1.0, "speaker": "agent", "text": "Hello", "ssn": "123-45-6789"},
        "Hello",
    ],
)
def test_malformed_transcript_entry_is_not_saved(entry):
    from pydantic import ValidationError

    from app.models import CallAttempt

    with get_session() as session:
        session.add(CallAttempt(ref_id="ref-1", transcript=[{"t_seconds": 0, "speaker": "agent", "text": "Hi"}, entry]))
        with pytest.raises(ValidationError):
            session.commit()
        session.rollback()
        assert session.exec(select(CallAttempt)).all() == []


def test_malformed_transcript_is_rejected_on_update():
    from pydantic import ValidationError

    from app.models import CallAttempt

    with get_session() as session:
        attempt = CallAttempt(ref_id="ref-1")
        session.add(attempt)
        session.commit()
        attempt.transcript = [{"t_seconds": 2.5, "speaker": "reference", "text": 7}]
        session.add(attempt)
        with pytest.raises(ValidationError):
            session.commit()


def test_valid_transcript_entry_saves():
    from app.models import CallAttempt

    with get_session() as session:
        attempt = CallAttempt(ref_id="ref-1", transcript=[{"t_seconds": 3, "speaker": "reference", "text": "She led the unit."}])
        session.add(attempt)
        session.commit()
        attempt_id = attempt.id
    with get_session() as session:
        saved = session.get(CallAttempt, attempt_id)
        assert saved.transcript == [{"t_seconds": 3.0, "speaker": "reference", "text": "She led the unit."}]
        assert isinstance(saved.transcript[0]["t_seconds"], float)


def test_confirmed_time_zone_clears_the_flag_on_every_open_check():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        import_workbook(session, "metro_health_vms")
        sunrise = check_for(session, "sunrise_staffing", "CAN-1006")
        metro = check_for(session, "metro_health_vms", "CAN-1006")
        assert "time_zone_inferred" in sunrise.flags and "time_zone_inferred" in metro.flags
        handle_candidate_message(session, metro.check_id, "I'm on Central time")
        assert "time_zone_inferred" not in session.get(Check, sunrise.check_id).flags
        assert "time_zone_inferred" not in session.get(Check, metro.check_id).flags
