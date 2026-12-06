import re

import pytest
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.models import CallAttempt, Check, Reference
from app.samples import sample_reply
from app.voice.prompt import build_assistant_prompt, first_message
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook


def _scheduled_ref(session, candidate_id="CAN-1001"):
    import_workbook(session, "sunrise_staffing", only={candidate_id})
    check = session.exec(select(Check).where(Check.candidate_id == candidate_id)).one()
    handle_candidate_message(session, check.check_id, sample_reply(load_client("sunrise_staffing"), candidate_id))
    for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all():
        handle_reference_message(session, ref.ref_id, "I'm free now")
    return session.exec(select(Reference).where(Reference.check_id == check.check_id, Reference.name == "Dana Cole")).one()


# ---- 1. Name accuracy ----


def test_prompt_asks_to_spell_names_once_and_read_them_back():
    prompt = build_assistant_prompt(load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole")
    lowered = prompt.lower()
    assert "spell" in lowered
    assert "person's name or an organization's name" in lowered
    assert re.search(r"so that's [A-Z](?:-[A-Z])+, correct\?", prompt, re.I)
    assert "only once per name" in lowered
    assert "unconfirmed" in lowered


def test_interview_extraction_asks_for_name_spellings(monkeypatch):
    from app import llm

    seen = {}

    def fake_parse(system, user, response_format):
        seen["system"] = system
        return response_format()

    monkeypatch.setattr(llm, "_parse", fake_parse)
    result = llm.extract_interview_llm([{"t_seconds": 1.0, "speaker": "reference", "text": "Hi"}], ["rehire"])
    assert result.name_spellings == []
    assert "name_spellings" in seen["system"]
    assert "confirmed" in seen["system"]


def test_unconfirmed_name_spellings_are_stored_with_the_call(monkeypatch):
    from app.llm import NameSpelling
    from app.voice import simulate
    from app.workflow import record_simulated_outcome

    original = simulate.build

    def with_spellings(scenario, candidate, ref):
        extract, transcript = original(scenario, candidate, ref)
        extract.name_spellings = [
            NameSpelling(name="Dana Cole", kind="person", spelled="D-A-N-A C-O-L-E", confirmed=True),
            NameSpelling(name="Mercy General", kind="organization", spelled=None, confirmed=False),
        ]
        return extract, transcript

    monkeypatch.setattr("app.workflow.build_simulation", with_spellings)
    with get_session() as session:
        ref = _scheduled_ref(session)
        record_simulated_outcome(session, ref.ref_id, "strong")
        attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id)).one()
        spellings = attempt.structured_answers["name_spellings"]
        assert spellings[0] == {"name": "Dana Cole", "kind": "person", "spelled": "D-A-N-A C-O-L-E", "confirmed": True}
        assert spellings[1]["confirmed"] is False
        assert attempt.structured_answers["unconfirmed_names"] == ["Mercy General"]


# ---- 2. Transcriber keyword hints ----

import json  # noqa: E402

import httpx  # noqa: E402


@pytest.fixture
def live_call(monkeypatch):
    monkeypatch.setenv("MESSAGING_MODE", "live")
    monkeypatch.setenv("VAPI_API_KEY", "11111111-2222-3333-4444-555555555555")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "66666666-7777-8888-9999-000000000000")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "a-long-shared-secret")
    monkeypatch.setattr("app.channels.sms._twilio_send", lambda to, body: "SM1")
    sent = []

    def fake_post(url, headers=None, json=None, timeout=None):
        sent.append(json)
        return httpx.Response(201, json={"id": f"call-{len(sent)}"}, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.voice.vapi.httpx.post", fake_post)

    def place():
        from app.workflow import start_call

        with get_session() as session:
            ref = _scheduled_ref(session)
            claims = {"title": ref.claimed_title, "from": ref.claimed_from, "to": ref.claimed_to, "org": ref.organization}
            start_call(session, ref.ref_id, force=True)
        return sent[-1], claims

    return place


def test_call_payload_boosts_known_names_but_not_claims(live_call):
    body, claims = live_call()
    transcriber = body["assistant"]["transcriber"]
    assert transcriber["provider"] == "deepgram"
    assert transcriber["model"] == "nova-3"
    assert {"Elena Park", "Dana Cole", claims["org"]} <= set(transcriber["keyterm"])
    text = json.dumps(transcriber)
    for claimed in (claims["title"], claims["from"], claims["to"]):
        assert claimed and claimed not in text
    for claimed in (claims["title"], claims["from"], claims["to"], claims["org"]):
        assert claimed not in body["assistant"]["model"]["messages"][0]["content"]


def test_older_deepgram_models_get_single_word_keyword_boosts(live_call, monkeypatch):
    monkeypatch.setenv("VAPI_TRANSCRIBER_MODEL", "nova-2")
    body, _ = live_call()
    transcriber = body["assistant"]["transcriber"]
    assert "keyterm" not in transcriber
    assert {"Elena:2", "Park:2", "Dana:2", "Cole:2", "Mercy:2", "General:2"} <= set(transcriber["keywords"])
    assert all(re.fullmatch(r"[A-Za-z0-9]+:2", word) for word in transcriber["keywords"])


def test_transcribers_without_hint_support_get_no_hints(live_call, monkeypatch):
    monkeypatch.setenv("VAPI_TRANSCRIBER_PROVIDER", "openai")
    monkeypatch.setenv("VAPI_TRANSCRIBER_MODEL", "gpt-4o-transcribe")
    body, _ = live_call()
    assert body["assistant"]["transcriber"] == {"provider": "openai", "model": "gpt-4o-transcribe", "language": "en"}


# ---- 3. Pronunciation ----


def test_spoken_text_uses_the_phonetic_company_name(monkeypatch):
    monkeypatch.setenv("SPOKEN_COMPANY_NAME", "Sennth")
    config = load_client("sunrise_staffing")
    prompt = build_assistant_prompt(config, candidate_name="Elena Park", reference_name="Dana Cole")
    opening = first_message(config, "Dana Cole", "Elena Park")
    for spoken in (prompt, opening):
        assert "Sennth" in spoken
        assert "Centh" not in spoken
    assert "Sunrise Staffing" in opening


def test_spoken_company_name_defaults_to_senth(monkeypatch):
    monkeypatch.delenv("SPOKEN_COMPANY_NAME", raising=False)
    assert "Senth" in first_message(load_client("sunrise_staffing"), "Dana Cole", "Elena Park")


def test_sms_text_does_not_change_with_the_spoken_name(monkeypatch):
    from app.models import Message

    def first_sms(spoken):
        from app.db import reset_db

        monkeypatch.setenv("SPOKEN_COMPANY_NAME", spoken)
        reset_db()
        with get_session() as session:
            import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
            bodies = [m.body for m in session.exec(select(Message).where(Message.direction == "outbound")).all()]
            return [re.sub(r"CHK-[0-9A-F]+", "CHK-ID", body) for body in bodies]

    first, second = first_sms("Senth"), first_sms("Zzenth")
    assert first == second
    assert not any("Senth" in body or "Zzenth" in body for body in first)


# ---- 4. Organization vs unit ----

from types import SimpleNamespace  # noqa: E402

from app.llm import ExtractedReference, ExtractedReferenceList  # noqa: E402

MESSY = (
    "my refs: dana cole, charge nurse at Mercy General 2024-02 to 2025-11, (202) 555-7311\n"
    "chris hale - coworker on 4 West, same hospital, 2024-06 to 2025-09, 202.555.7411"
)


def _llm_returns(monkeypatch, *refs):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real-0000000000")
    seen = {}

    def fake_parse(system, user, response_format):
        seen["system"] = system
        return ExtractedReferenceList(references=list(refs))

    monkeypatch.setattr("app.llm._parse", fake_parse)
    return seen


def _dana(**kw):
    return ExtractedReference(name="Dana Cole", phone="(202) 555-7311", relationship="charge nurse", is_supervisor=True, organization="Mercy General", claimed_from="2024-02", claimed_to="2025-11", **kw)


@pytest.mark.parametrize(
    "chris",
    [
        {"organization": "4 West, same hospital"},
        {"organization": "same hospital", "unit": "4 West"},
        {"organization": "4 West", "unit": None},
        {"organization": "Mercy General 4 West"},
    ],
    ids=["unit-and-same-in-org", "unit-split-by-model", "unit-only", "org-with-unit-suffix"],
)
def test_messy_reply_separates_unit_and_resolves_same_hospital(monkeypatch, chris):
    seen = _llm_returns(
        monkeypatch,
        _dana(),
        ExtractedReference(name="Chris Hale", phone="202.555.7411", relationship="coworker", claimed_from="2024-06", claimed_to="2025-09", **chris),
    )
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        check = session.exec(select(Check)).one()
        handle_candidate_message(session, check.check_id, MESSY)
        refs = {ref.name: ref for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()}
    assert refs["Dana Cole"].organization == "Mercy General" and refs["Dana Cole"].unit is None
    if chris["organization"] == "4 West" and chris.get("unit") is None:
        assert refs["Chris Hale"].unit == "4 West"
        assert refs["Chris Hale"].organization in {None, "Mercy General"}
    else:
        assert refs["Chris Hale"].organization == "Mercy General"
        assert refs["Chris Hale"].unit == "4 West"
    assert "unit" in seen["system"] and "same hospital" in seen["system"]


def test_rule_parser_moves_a_unit_out_of_the_organization_column():
    from app.workflow import _parse_reference_text, _resolve_organizations

    parsed = _parse_reference_text(
        "Dana Cole | supervisor | yes | RN | Mercy General | 2024-02 to 2025-11 | +1 202-555-7311 | \n"
        "Chris Hale | colleague | no | RN | ICU, same hospital | 2024-06 to 2025-09 | +1 202-555-7411 | "
    )
    resolved = _resolve_organizations(parsed.references)
    assert [(r.organization, r.unit) for r in resolved] == [("Mercy General", None), ("Mercy General", "ICU")]


def test_plain_organization_names_are_left_alone():
    from app.workflow import _resolve_organizations

    names = ["Riverside Medical Group - North", "Mercy General, Chicago", "Department of Veterans Affairs"]
    resolved = _resolve_organizations([ExtractedReference(name="A", phone="", organization=name) for name in names])
    assert [(r.organization, r.unit) for r in resolved] == [(name, None) for name in names]


# ---- 5. Retry delay ----

from datetime import timedelta  # noqa: E402

from app.models import Candidate  # noqa: E402

MIDDAY_EVERYWHERE = "2026-12-09T19:00:00+00:00"


def _retry_after_no_answer(session, config):
    from app.clock import now
    from app.workflow import _fail_call

    ref = _scheduled_ref(session)
    check = session.get(Check, ref.check_id)
    candidate = session.exec(select(Candidate).where(Candidate.candidate_id == check.candidate_id)).one()
    attempt = CallAttempt(ref_id=ref.ref_id)
    session.add(attempt)
    ref.call_attempts = 1
    _fail_call(session, check, ref, config, candidate, attempt)
    return ref.scheduled_at - now()


@pytest.mark.parametrize(
    "client_value, env_seconds, expected",
    [
        (None, None, timedelta(minutes=15)),
        (3, None, timedelta(minutes=3)),
        (3, "30", timedelta(seconds=30)),
        (None, "45", timedelta(seconds=45)),
    ],
    ids=["default", "per-client", "env-overrides-client", "env-overrides-default"],
)
def test_no_answer_retry_delay_is_configurable(monkeypatch, client_value, env_seconds, expected):
    monkeypatch.setenv("REFCHECK_NOW", MIDDAY_EVERYWHERE)
    if env_seconds is None:
        monkeypatch.delenv("RETRY_DELAY_SECONDS", raising=False)
    else:
        monkeypatch.setenv("RETRY_DELAY_SECONDS", env_seconds)
    config = load_client("sunrise_staffing")
    assert config.retry_delay_minutes == 15
    if client_value is not None:
        config = config.model_copy(update={"retry_delay_minutes": client_value})
    with get_session() as session:
        assert _retry_after_no_answer(session, config) == expected


def test_retry_outside_the_call_window_waits_for_the_window(monkeypatch):
    from app.scheduling import within_window

    monkeypatch.setenv("REFCHECK_NOW", "2026-12-09T21:58:00+00:00")
    monkeypatch.setenv("RETRY_DELAY_SECONDS", "600")
    config = load_client("sunrise_staffing")
    with get_session() as session:
        delay = _retry_after_no_answer(session, config)
        ref = session.exec(select(Reference).where(Reference.name == "Dana Cole")).one()
        check = session.get(Check, ref.check_id)
        candidate = session.exec(select(Candidate).where(Candidate.candidate_id == check.candidate_id)).one()
        from app.workflow import effective_zone

        assert within_window(ref.scheduled_at, effective_zone(candidate, ref), config.call_window)
        assert delay >= timedelta(seconds=600)


def test_retry_delay_seconds_must_be_a_positive_number(monkeypatch):
    from app.workflow import retry_delay

    config = load_client("sunrise_staffing")
    for bad in ["", "abc", "0", "-5"]:
        monkeypatch.setenv("RETRY_DELAY_SECONDS", bad)
        assert retry_delay(config) == timedelta(minutes=15)


# ---- 6. Captured Vapi payloads become fixtures without personal data ----

CAPTURED = {
    "message": {
        "type": "end-of-call-report",
        "endedReason": "customer-ended-call",
        "call": {
            "id": "real-call-id",
            "orgId": "real-org-id",
            "customer": {"number": "+12025559876", "name": "Gurpreet Singh"},
            "monitor": {"listenUrl": "wss://phone-call-websocket.aws-us-west-2-backend-production1.vapi.ai/x/listen"},
        },
        "assistant": {
            "firstMessage": "Hi Gurpreet Singh, this is an AI assistant from Senth, calling for Sunrise Staffing.",
            "server": {"url": "https://abc.ngrok.app/webhooks/vapi", "secret": "whsec-real-secret"},
            "metadata": {"attempt_id": 42},
        },
        "customer": {"number": "+1 (202) 555-9876"},
        "recordingUrl": "https://storage.vapi.ai/real-call-id-mono.wav",
        "stereoRecordingUrl": "https://storage.vapi.ai/real-call-id-stereo.wav",
        "artifact": {
            "messages": [
                {"role": "bot", "message": "Hi Gurpreet Singh, about Jordan Reyes.", "secondsFromStart": 0.5},
                {"role": "user", "message": "Sure, email me at gurpreet@example.org or call 202-555-9876.", "secondsFromStart": 3.0},
            ],
            "recording": {"mono": {"combinedUrl": "https://storage.vapi.ai/real-call-id-mono.wav"}},
        },
    }
}


def test_captured_payload_is_stripped_of_personal_data():
    from app.voice.sanitize import sanitize_payload

    clean = sanitize_payload(CAPTURED, {"Gurpreet Singh": "Dana Cole", "Jordan Reyes": "Elena Park"}, call_id="fixture-call")
    text = json.dumps(clean)
    for secret in ["Gurpreet", "gurpreet@", "Jordan", "555-9876", "5559876", "whsec-real-secret", "ngrok", "storage.vapi.ai", "real-call-id", "real-org-id", "wss://"]:
        assert secret not in text
    message = clean["message"]
    assert message["call"]["id"] == "fixture-call"
    assert message["customer"]["number"] == "+15555550199"
    assert message["assistant"]["metadata"] == {"attempt_id": 1}
    assert message["artifact"]["messages"][0]["message"] == "Hi Dana Cole, about Elena Park."
    assert message["artifact"]["messages"][1]["secondsFromStart"] == 3.0
    assert message["endedReason"] == "customer-ended-call"


def test_committed_fixture_has_no_personal_data():
    from pathlib import Path

    from app.voice.sanitize import personal_data_left

    fixture = json.loads((Path(__file__).parent / "fixtures" / "vapi_end_of_call.json").read_text())
    assert personal_data_left(fixture) == []
    assert personal_data_left(CAPTURED)
