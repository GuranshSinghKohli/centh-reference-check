"""Live check CHK-028C7B02: the tester answered Chris Hale's call as Dana Cole."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import llm
from app.db import get_session
from app.main import app
from app.models import CallAttempt, Check, Reference
from app.voice.spelling import verify_identity
from app.workflow import handle_vapi_event, start_call
from tests.test_live_run_fixes import _references_scheduled, _report, saturday  # noqa: F401

CHRIS_CALL = json.loads((Path(__file__).parent / "fixtures" / "chk_028c7b02_chris_call.json").read_text())


def _messages(transcript):
    return [("bot" if line["speaker"] == "agent" else "user", line["text"]) for line in transcript]


def _scored(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, allow_llm=True: [])
    monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: llm.InterviewExtract(relationship_confirmed=True))


# ---- Spelling after a first reply with no letters ----


def test_a_spelling_after_a_reply_without_letters_is_still_read():
    identity = verify_identity(CHRIS_CALL, reference_name="Chris Hale", organization="Mercy General")
    assert identity["reference_name"]["spelled"] == "D-A-N-A E-O-N-E"
    assert identity["reference_name"]["status"] == "mismatch"
    assert identity["organization"]["value"] == "Mercy General"
    assert identity["organization"]["status"] == "confirmed"


def test_a_refused_read_back_waits_for_the_corrected_spelling():
    transcript = [
        {"t_seconds": 0.0, "speaker": "agent", "text": "Could you please spell your first and last name?"},
        {"t_seconds": 2.0, "speaker": "reference", "text": "Sure, it's Dana."},
        {"t_seconds": 4.0, "speaker": "agent", "text": "Please go ahead."},
        {"t_seconds": 6.0, "speaker": "reference", "text": "D a n a. C o l e."},
        {"t_seconds": 8.0, "speaker": "agent", "text": "So that's D-A-N-A C-O-L-D, correct?"},
        {"t_seconds": 10.0, "speaker": "reference", "text": "No, not quite."},
        {"t_seconds": 12.0, "speaker": "agent", "text": "Please spell it again."},
        {"t_seconds": 14.0, "speaker": "reference", "text": "C o l e."},
        {"t_seconds": 16.0, "speaker": "agent", "text": "So that's D-A-N-A C-O-L-E, correct?"},
        {"t_seconds": 18.0, "speaker": "reference", "text": "Yes."},
    ]
    item = verify_identity(transcript, reference_name="Dana Cole", organization=None)["reference_name"]
    assert item["status"] == "confirmed" and item["spelled"] == "D-A-N-A C-O-L-E"


def test_the_wrong_person_spelling_their_name_flags_the_check(saturday, monkeypatch):  # noqa: F811
    _scored(monkeypatch)
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, chris.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "assistant-ended-call", _messages(CHRIS_CALL)))
        assert "identity_mismatch" in session.get(Check, chris.check_id).flags
        identity = session.get(CallAttempt, 1).structured_answers["identity"]
        assert identity["reference_name"]["status"] == "mismatch"
        check_id = chris.check_id
    body = TestClient(app).get(f"/api/checks/{check_id}").json()
    assert "identity_mismatch" in body["check"]["flags"]


# ---- Hanging up after the last answer ----

BEFORE_GOODBYE = CHRIS_CALL[:-1]


def test_a_complete_last_answer_counts_even_if_the_agent_never_moved_on():
    from app.client_config import load_client
    from app.voice.progress import interview_progress

    progress = interview_progress(BEFORE_GOODBYE, load_client("sunrise_staffing"), reference_name="Chris Hale", organization="Mercy General")
    assert progress["remaining"] == []


def test_a_last_answer_that_stops_mid_sentence_is_still_unanswered():
    from app.client_config import load_client
    from app.voice.progress import interview_progress

    cut = [*BEFORE_GOODBYE[:-1], {**BEFORE_GOODBYE[-1], "text": "Yeah. I think she's very easy to work with, and"}]
    progress = interview_progress(cut, load_client("sunrise_staffing"), reference_name="Chris Hale", organization="Mercy General")
    assert progress["remaining"] == ["working_style"]


def test_hanging_up_after_every_question_was_answered_completes_the_reference(saturday, monkeypatch):  # noqa: F811
    _scored(monkeypatch)
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, chris.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "customer-ended-call", _messages(BEFORE_GOODBYE)))
        assert session.get(CallAttempt, 1).status == "completed"
        assert session.get(Reference, chris.ref_id).status == "completed"
        start_call(session, dana.ref_id, force=True)
    assert saturday[-1]["reference_name"] == "Dana Cole" and saturday[-1]["resume"] is None


# ---- Resume call opening ----

RESUME_LINE = "We got cut off earlier — I just have a few more questions."


def test_a_resumed_call_opens_with_the_cut_off_line_and_skips_what_was_answered(monkeypatch):
    from app.client_config import load_client
    from app.voice.prompt import Resume
    from app.voice.vapi import place_call

    payloads = []
    monkeypatch.setattr("app.voice.vapi.create_call", lambda payload: payloads.append(payload) or "vapi-2")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-id")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.invalid")
    resume = Resume(skip_name=True, skip_organization=True, remaining=["recall_role", "rehire"])
    place_call(config=load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole", attempt_id=2, resume=resume)
    assistant = payloads[0]["assistant"]
    opening = assistant["firstMessage"]
    assert opening.startswith("Hi, may I speak with Dana Cole?")
    assert opening.endswith(RESUME_LINE)
    prompt = assistant["model"]["messages"][0]["content"]
    assert "do not say it again" in prompt
    assert "Could you please spell your first and last name?" not in prompt
    assert "When did you work together?" not in prompt
    assert "What was their role while you worked together?" in prompt


def test_a_first_call_does_not_say_it_was_cut_off(monkeypatch):
    from app.client_config import load_client
    from app.voice.prompt import build_assistant_prompt, first_message

    config = load_client("sunrise_staffing")
    assert "cut off" not in first_message(config, "Dana Cole", "Elena Park")
    assert "cut off" not in build_assistant_prompt(config, candidate_name="Elena Park", reference_name="Dana Cole")


# ---- Replies from the shared test phone ----


def _texted_in_order(session):
    from sqlmodel import select

    from app.models import Message
    from tests.test_live_call_fixes import _refs_in_two_zones

    refs = {ref.ref_id: ref for ref in _refs_in_two_zones(session).values()}
    texts = session.exec(select(Message).where(Message.direction == "outbound").order_by(Message.id)).all()
    return [refs[message.party] for message in texts if message.party in refs]


def test_a_plain_reply_with_two_references_waiting_asks_which_one():
    from tests.test_live_call_fixes import _last_text

    from app.channels.sms import test_phone
    from app.workflow import handle_inbound_sms

    with get_session() as session:
        first, last = _texted_in_order(session)
        handle_inbound_sms(session, test_phone(), "Now")
        assert session.get(Reference, last.ref_id).status == "contacted"
        assert session.get(Reference, first.ref_id).status == "contacted"
        assert "Which one are you?" in _last_text(session, last)


def test_a_reply_that_names_a_waiting_reference_goes_to_that_reference():
    from app.channels.sms import test_phone
    from app.workflow import handle_inbound_sms

    with get_session() as session:
        first, last = _texted_in_order(session)
        handle_inbound_sms(session, test_phone(), f"{first.name.split()[0]} here, now works")
        assert session.get(Reference, first.ref_id).status == "scheduled"
        assert session.get(Reference, last.ref_id).status == "contacted"


def test_calling_you_now_names_the_reference_being_called():
    from tests.test_live_call_fixes import _last_text

    from app.channels.sms import test_phone
    from app.workflow import handle_inbound_sms

    with get_session() as session:
        first, last = _texted_in_order(session)
        handle_inbound_sms(session, test_phone(), f"{last.name.split()[0]}, now")
        assert _last_text(session, last).startswith(f"Great, {last.name.split()[0]} — calling you now.")
