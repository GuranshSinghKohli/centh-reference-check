"""Fixes from the live call CHK-DAAF64AD (Saturday night, Dana Cole and Chris Hale)."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.main import app
from app.models import CallAttempt, Check, Reference
from app.voice.prompt import build_assistant_prompt, first_message
from app.workflow import handle_vapi_event, start_call
from tests.test_live_run_fixes import _events, _references_scheduled, _report, saturday  # noqa: F401

OPENING = "Hi, may I speak with Dana Cole? I'm an AI assistant from Senth calling on behalf of Sunrise Staffing about a reference for Elena Park."


# ---- 1. Opening and wrong person ----


def test_opening_asks_for_the_reference_and_names_client_and_candidate(monkeypatch):
    monkeypatch.delenv("SPOKEN_COMPANY_NAME", raising=False)
    assert first_message(load_client("sunrise_staffing"), "Dana Cole", "Elena Park") == OPENING


def test_prompt_confirms_the_person_then_discloses_recording_and_ends_politely_for_the_wrong_person():
    prompt = build_assistant_prompt(load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole")
    assert "confirm they are Dana Cole" in prompt
    assert "This call is recorded" in prompt
    assert "wrong person" in prompt and "end the call" in prompt


def test_live_call_opening_carries_the_candidate_name(monkeypatch):
    payloads = []
    monkeypatch.setattr("app.voice.vapi.create_call", lambda payload: payloads.append(payload) or "vapi-1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-id")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.invalid")
    from app.voice.vapi import place_call

    place_call(config=load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole", attempt_id=1)
    assert payloads[0]["assistant"]["firstMessage"].startswith("Hi, may I speak with Dana Cole?")
    assert "about a reference for Elena Park" in payloads[0]["assistant"]["firstMessage"]


@pytest.mark.parametrize(
    "reply, wrong",
    [
        ("Sorry, you have the wrong number.", True),
        ("No, this isn't Dana.", True),
        ("There's no one here by that name.", True),
        ("I'm not Dana, I think you want my sister.", True),
        ("Yes, speaking.", False),
        ("I'm not sure I have time, but go ahead.", False),
    ],
)
def test_wrong_person_is_read_from_the_first_replies(reply, wrong):
    from app.voice.vapi import wrong_person

    transcript = [
        {"t_seconds": 0.0, "speaker": "agent", "text": OPENING},
        {"t_seconds": 4.0, "speaker": "reference", "text": reply},
    ]
    assert wrong_person(transcript, "Dana Cole") is wrong


def test_a_later_mention_of_the_wrong_number_is_not_a_wrong_person():
    from app.voice.vapi import wrong_person

    transcript = [
        {"t_seconds": 0.0, "speaker": "agent", "text": OPENING},
        {"t_seconds": 4.0, "speaker": "reference", "text": "Yes, this is Dana."},
        {"t_seconds": 8.0, "speaker": "reference", "text": "Sure."},
        {"t_seconds": 12.0, "speaker": "reference", "text": "She once called the wrong number for a code and fixed it fast."},
    ]
    assert wrong_person(transcript, "Dana Cole") is False


def test_wrong_person_ends_the_reference_flags_the_check_and_does_not_retry(saturday, monkeypatch):  # noqa: F811
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "assistant-ended-call", [("bot", OPENING), ("user", "Sorry, you have the wrong number.")]))
        attempt = session.get(CallAttempt, 1)
        assert attempt.status == "failed" and attempt.ended_reason == "wrong_person"
        assert attempt.transcript[1]["text"] == "Sorry, you have the wrong number."
        assert session.get(Reference, dana.ref_id).status == "wrong_person"
        check = session.get(Check, dana.check_id)
        assert "wrong_person" in check.flags
        assert not _events(session, dana.check_id, "call_retry_scheduled")
        assert _events(session, dana.check_id, "call_not_completed")[-1]["outcome"] == "wrong_person"
        check_id = check.check_id
    body = TestClient(app).get(f"/api/checks/{check_id}").json()
    assert "wrong_person" in body["check"]["flags"]
    assert {ref["name"]: ref["status"] for ref in body["references"]}["Dana Cole"] == "wrong_person"
    desk = TestClient(app).get(f"/checks/{check_id}").text
    assert "wrong person" in desk
