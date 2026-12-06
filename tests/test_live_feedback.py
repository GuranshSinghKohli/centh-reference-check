"""Feedback from the live run of CHK-2C51DE24."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import llm
from app.client_config import load_client
from app.db import get_session
from app.main import app
from app.models import CallAttempt, Check, Reference
from app.samples import sample_reply
from app.workflow import handle_candidate_message, handle_reference_message, handle_vapi_event, import_workbook, start_call

SUNRISE = load_client("sunrise_staffing")


def _refs(session, candidate_id="CAN-1001", reply=None):
    import_workbook(session, "sunrise_staffing", only={candidate_id})
    check = session.exec(select(Check).where(Check.candidate_id == candidate_id)).one()
    handle_candidate_message(session, check.check_id, reply or sample_reply(SUNRISE, candidate_id))
    refs = session.exec(select(Reference).where(Reference.check_id == check.check_id).order_by(Reference.name)).all()
    for ref in refs:
        handle_reference_message(session, ref.ref_id, "I'm free now")
    return check, refs


@pytest.fixture
def live_call(monkeypatch):
    monkeypatch.setattr("app.workflow.place_call", lambda **kwargs: "vapi-1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, allow_llm=True: [])

    def run(session, ref, messages, extract=None):
        monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: extract or llm.InterviewExtract(relationship_confirmed=True))
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, ref.ref_id, force=True)
        payload = [{"role": role, "message": text, "secondsFromStart": float(i * 3)} for i, (role, text) in enumerate(messages)]
        handle_vapi_event(session, {"message": {"type": "end-of-call-report", "endedReason": "customer-ended-call", "call": {"id": "vapi-1"}, "artifact": {"messages": payload}}})
        monkeypatch.setenv("MESSAGING_MODE", "simulated")

    return run


# ---- 1. Company name shown as "Centh" ----


@pytest.mark.parametrize("heard", ["Senth", "Synth", "Cent", "senth"])
def test_agent_lines_show_centh_for_any_transcriber_variant(heard):
    from app.display import display_transcript

    raw = [
        {"t_seconds": 0.0, "speaker": "agent", "text": f"Hi, this is an AI assistant from {heard}. Calling for Sunrise Staffing."},
        {"t_seconds": 3.0, "speaker": "reference", "text": f"Oh, {heard}? Sure."},
    ]
    shown = display_transcript(raw)
    assert shown[0]["text"] == "Hi, this is an AI assistant from Centh. Calling for Sunrise Staffing."
    assert shown[1]["text"] == f"Oh, {heard}? Sure."
    assert raw[0]["text"].endswith(f"from {heard}. Calling for Sunrise Staffing.")


def test_the_configured_spoken_name_is_shown_as_centh(monkeypatch):
    from app.display import display_text

    monkeypatch.setenv("SPOKEN_COMPANY_NAME", "Sennth")
    assert display_text("This is Sennth calling.", "agent") == "This is Centh calling."
    assert display_text("The percent and the scent stay.", "agent") == "The percent and the scent stay."


def test_raw_transcript_is_stored_unchanged_and_the_desk_shows_centh(live_call):
    with get_session() as session:
        check, (chris, dana) = _refs(session)
        live_call(session, dana, [("bot", "Hi Dana, this is an AI assistant from Synth, calling for Sunrise Staffing."), ("user", "Yes, I supervised her.")])
        stored = session.exec(select(CallAttempt).where(CallAttempt.ref_id == dana.ref_id)).one().transcript
        assert "from Synth," in stored[0]["text"]
        check_id = check.check_id
    html = TestClient(app).get(f"/checks/{check_id}").text
    assert "AI assistant from Centh, calling for Sunrise Staffing." in html
    assert "Synth" not in html


def test_report_text_shows_centh(live_call):
    extract = llm.InterviewExtract(
        relationship_confirmed=True,
        findings=[llm.FindingDraft(claim="The Senth assistant confirmed the relationship.", quote="Hi Dana, this is an AI assistant from Senth.", t_seconds=0.0)],
    )
    with get_session() as session:
        check, (chris, dana) = _refs(session)
        live_call(session, dana, [("bot", "Hi Dana, this is an AI assistant from Senth."), ("user", "Yes, I supervised her.")], extract)
        attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == dana.ref_id)).one()
        finding = attempt.structured_answers["findings"][0]
        assert finding["claim"] == "The Centh assistant confirmed the relationship."
        assert finding["quote"] == "Hi Dana, this is an AI assistant from Centh."
