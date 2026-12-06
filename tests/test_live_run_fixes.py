"""Fixes from the first live run (check CHK-8E9909C9, Saturday evening)."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import llm
from app.client_config import load_client
from app.db import get_session
from app.main import app
from app.models import CallAttempt, Check, Event, Reference
from app.samples import sample_reply
from app.workflow import handle_candidate_message, handle_reference_message, handle_vapi_event, import_workbook, run_due, start_call

SATURDAY_EVENING = "2026-12-06T01:00:00+00:00"  # Saturday 8 PM in New York, outside every call window
THIRTY_SECONDS_LATER = "2026-12-06T01:00:30+00:00"


# ---- OpenAI strict structured outputs ----


def _strict_problems(schema: dict, path: str = "$") -> list[str]:
    problems = []
    if schema.get("type") == "object" or "properties" in schema:
        if schema.get("additionalProperties") is not False:
            problems.append(f"{path}: open-ended object")
        if sorted(schema.get("required", [])) != sorted(schema.get("properties", {})):
            problems.append(f"{path}: required does not list every property")
    for key, value in schema.items():
        if isinstance(value, dict):
            problems += _strict_problems(value, f"{path}.{key}")
        elif isinstance(value, list):
            problems += [p for i, item in enumerate(value) if isinstance(item, dict) for p in _strict_problems(item, f"{path}.{key}[{i}]")]
    return problems


@pytest.mark.parametrize("model", [llm.ExtractedReferenceList, llm.InterviewExtract, llm.NarrativeDraft, llm.RedactionList])
def test_every_llm_response_format_is_valid_for_openai_strict_mode(model):
    from openai.lib._pydantic import to_strict_json_schema

    assert _strict_problems(to_strict_json_schema(model)) == []


def test_interview_answers_still_accept_a_question_to_answer_mapping():
    extract = llm.InterviewExtract(answers={"rehire": "Yes"})
    assert extract.answer_map() == {"rehire": "Yes"}
    assert llm.InterviewExtract(answers=[{"question_id": "rehire", "answer": "Yes"}]).answer_map() == {"rehire": "Yes"}


# ---- Live-call helpers ----


@pytest.fixture
def saturday(monkeypatch):
    monkeypatch.setenv("REFCHECK_NOW", SATURDAY_EVENING)
    monkeypatch.setenv("RETRY_DELAY_SECONDS", "30")
    placed: list[dict] = []

    def fake_place_call(**kwargs):
        placed.append(kwargs)
        return f"vapi-{len(placed)}"

    monkeypatch.setattr("app.workflow.place_call", fake_place_call)
    return placed


def _references_scheduled(session):
    """Collect references in simulated mode (no SMS leaves), then switch to live calling."""
    import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
    check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
    handle_candidate_message(session, check.check_id, sample_reply(load_client("sunrise_staffing"), "CAN-1001"))
    for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all():
        handle_reference_message(session, ref.ref_id, "I'm free now")
    return session.exec(select(Reference).where(Reference.check_id == check.check_id).order_by(Reference.name)).all()


def _report(call_id: str, ended_reason: str, messages: list[tuple[str, str]] | None = None) -> dict:
    artifact = [{"role": role, "message": text, "secondsFromStart": float(i * 3)} for i, (role, text) in enumerate(messages or [])]
    return {"message": {"type": "end-of-call-report", "endedReason": ended_reason, "call": {"id": call_id}, "artifact": {"messages": artifact}}}


def _events(session, check_id, kind):
    return [e.payload for e in session.exec(select(Event).where(Event.check_id == check_id, Event.type == kind).order_by(Event.id)).all()]


# ---- 1. Operator override outside the call window ----


def test_manual_call_outside_the_window_is_recorded_as_an_operator_override(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        attempt = start_call(session, dana.ref_id, force=True)
        assert attempt is not None and attempt.window_override == "operator"
        assert _events(session, dana.check_id, "call_started")[-1]["window_override"] == "operator"


def test_no_answer_after_an_operator_override_retries_outside_the_window(saturday, monkeypatch):
    from datetime import datetime

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "customer-did-not-answer"))
        ref = session.get(Reference, dana.ref_id)
        assert ref.status == "scheduled"
        assert ref.scheduled_at.replace(tzinfo=None) == datetime.fromisoformat(THIRTY_SECONDS_LATER).replace(tzinfo=None)
        retry = _events(session, dana.check_id, "call_retry_scheduled")[-1]
        assert retry["at"] == THIRTY_SECONDS_LATER and retry["window_override"] == "operator"

    monkeypatch.setenv("REFCHECK_NOW", THIRTY_SECONDS_LATER)
    with get_session() as session:
        run_due(session)
        attempts = session.exec(select(CallAttempt).where(CallAttempt.ref_id == dana.ref_id).order_by(CallAttempt.id)).all()
        assert [a.window_override for a in attempts] == ["operator", "operator"]
        assert attempts[-1].status == "in_progress"
    assert len(saturday) == 2


def test_scheduled_retries_without_an_override_still_wait_for_the_window(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        dana_row = session.get(Reference, dana.ref_id)
        dana_row.scheduled_at = None
        session.add(dana_row)
        session.commit()
        assert start_call(session, dana.ref_id) is None
    assert saturday == []


def test_operator_can_call_a_reference_after_the_check_went_to_review(saturday, monkeypatch):
    from app.states import transition

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        check = session.get(Check, chris.check_id)
        transition(session, check, "needs_review", "llm_unavailable")
        session.commit()
        monkeypatch.setenv("MESSAGING_MODE", "live")
        attempt = start_call(session, chris.ref_id, force=True)
        assert attempt is not None
        assert session.get(Check, chris.check_id).state == "interviewing"
        assert _events(session, chris.check_id, "state_changed")[-1]["reason"] == "operator_call"


def test_an_unscored_call_does_not_leave_the_reference_stuck_calling(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "assistant-ended-call", [("bot", "Hi Dana."), ("user", "Yes, I supervised her.")]))
        assert session.get(CallAttempt, 1).ended_reason == "missing_openai_key"
        assert session.get(Reference, dana.ref_id).status != "calling"
        assert start_call(session, dana.ref_id, force=True) is not None


def test_a_stale_calling_status_without_an_open_attempt_does_not_block_a_manual_call(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        row = session.get(Reference, dana.ref_id)
        row.status = "calling"
        session.add(row)
        session.commit()
        monkeypatch.setenv("MESSAGING_MODE", "live")
        assert start_call(session, dana.ref_id, force=True) is not None
    assert len(saturday) == 1


def test_desk_explains_why_no_call_was_placed(saturday, monkeypatch):
    from app.states import transition

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        ref_id = chris.ref_id
        transition(session, session.get(Check, chris.check_id), "cancelled", "test")
        session.commit()
    monkeypatch.setenv("MESSAGING_MODE", "live")
    response = TestClient(app).post(f"/references/{ref_id}/call", follow_redirects=False)
    assert "check+is+cancelled" in response.headers["location"] or "check%20is%20cancelled" in response.headers["location"]


# ---- 2. DEMO_IGNORE_CALL_WINDOW ----


def test_demo_mode_ignores_the_call_window(saturday, monkeypatch):
    monkeypatch.setenv("DEMO_IGNORE_CALL_WINDOW", "1")
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        assert _events(session, dana.check_id, "call_scheduled")[-1]["reason"] == "call_me_now"
        monkeypatch.setenv("MESSAGING_MODE", "live")
        monkeypatch.setenv("REFCHECK_NOW", "2026-12-06T01:05:00+00:00")
        run_due(session)
        attempt = session.exec(select(CallAttempt)).first()
        assert attempt.window_override == "demo"
        assert _events(session, dana.check_id, "call_started")[-1]["window_override"] == "demo"


def test_call_window_applies_when_demo_mode_is_off(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        assert _events(session, dana.check_id, "call_scheduled")[-1]["reason"] == "next_window"
        monkeypatch.setenv("MESSAGING_MODE", "live")
        monkeypatch.setenv("REFCHECK_NOW", "2026-12-06T01:05:00+00:00")
        run_due(session)
        assert session.exec(select(CallAttempt)).first() is None


# ---- 3. Voicemail is a no-answer ----

GREETING = "Hi, you've reached Dana. I can't take your call right now. Please leave a message after the tone."


@pytest.mark.parametrize(
    "ended_reason, messages",
    [
        ("voicemail", [("bot", "Hi Dana Cole, this is an AI assistant from Senth.")]),
        ("customer-ended-call", [("user", GREETING), ("bot", "Hi Dana Cole, this is an AI assistant from Senth.")]),
        ("customer-ended-call", [("user", "The person you are calling is not available. At the tone, please record your message."), ("user", "When you have finished recording, you may hang up.")]),
        ("assistant-ended-call", [("bot", "Hi Dana Cole, this is an AI assistant from Senth. Is now still a good time?")]),
    ],
    ids=["vapi-says-voicemail", "greeting-only", "carrier-voicemail", "no-human-turns"],
)
def test_voicemail_or_no_human_turns_retries_instead_of_completing(saturday, monkeypatch, ended_reason, messages):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", ended_reason, messages))
        attempt = session.get(CallAttempt, 1)
        assert attempt.status == "failed"
        assert attempt.ended_reason in {"voicemail", "no_answer"}
        assert attempt.vapi_ended_reason == ended_reason
        assert session.get(Reference, dana.ref_id).status == "scheduled"
        assert _events(session, dana.check_id, "call_retry_scheduled")


def test_a_human_who_mentions_voicemail_is_still_an_interview():
    from app.voice.vapi import call_outcome

    transcript = [
        {"t_seconds": 0.0, "speaker": "agent", "text": "Is now still a good time?"},
        {"t_seconds": 3.0, "speaker": "reference", "text": "Yes, sorry, I almost let it go to voicemail."},
        {"t_seconds": 6.0, "speaker": "reference", "text": "I supervised her on nights for two years."},
        {"t_seconds": 9.0, "speaker": "agent", "text": "Thank you for your time. Goodbye."},
    ]
    assert call_outcome("customer-ended-call", transcript) == "completed"


def test_call_payload_enables_vapi_voicemail_detection(monkeypatch):
    from app.voice.vapi import build_call_payload

    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-id")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.invalid")
    monkeypatch.setenv("VAPI_VOICEMAIL_DETECTION", "on")
    payload = build_call_payload(system_prompt="p", opening="o", metadata={})
    assert payload["assistant"]["voicemailDetection"]["provider"] == "vapi"
    assert "voicemailMessage" not in payload["assistant"]

    monkeypatch.setenv("VAPI_VOICEMAIL_DETECTION", "off")
    assert build_call_payload(system_prompt="p", opening="o", metadata={})["assistant"]["voicemailDetection"] == "off"


# ---- 4. Desk shows the last call and the next retry ----


def _reference_card(html: str, name: str) -> str:
    start = html.index(f">{name}</h3>")
    return html[start : html.index("</article>", start)]


def test_desk_shows_last_call_outcome_ended_reason_and_next_retry(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        check_id = dana.check_id
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "customer-did-not-answer"))
    card = _reference_card(TestClient(app).get(f"/checks/{check_id}").text, "Dana Cole")
    assert "Last call: no answer" in card
    assert "customer-did-not-answer" in card
    assert "outside the call window (operator)" in card
    assert "Next retry" in card and "01:00:30 UTC" in card
    assert "Last call" not in _reference_card(TestClient(app).get(f"/checks/{check_id}").text, "Chris Hale")


def test_desk_shows_an_unscored_call_as_completed_not_scored(saturday, monkeypatch):
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        check_id = dana.check_id
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "assistant-ended-call", [("bot", "Hi."), ("user", "I supervised her for two years.")]))
    card = _reference_card(TestClient(app).get(f"/checks/{check_id}").text, "Dana Cole")
    assert "Last call: completed, not scored (missing openai key)" in card
    assert "assistant-ended-call" in card
    assert "Next retry" not in card


# ---- Schema upgrades keep an existing database ----


def test_init_db_adds_new_nullable_columns_to_an_existing_database(tmp_path):
    import sqlite3

    from app import db

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE call_attempts (id INTEGER PRIMARY KEY, ref_id VARCHAR NOT NULL, status VARCHAR NOT NULL, started_at DATETIME NOT NULL)")
        conn.execute("INSERT INTO call_attempts VALUES (1, 'r1', 'completed', '2026-12-06 00:00:00')")
    saved = db.engine
    db.engine = None
    try:
        db.init_db(f"sqlite:///{path}")
        db.engine.dispose()
    finally:
        db.engine = saved
    with sqlite3.connect(path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(call_attempts)")}
        assert {"window_override", "vapi_ended_reason", "vapi_call_id"} <= columns
        assert conn.execute("SELECT ref_id FROM call_attempts").fetchall() == [("r1",)]
