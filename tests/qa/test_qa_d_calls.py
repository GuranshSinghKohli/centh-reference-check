"""D. Calls: unanswered calls and retries, interrupted calls, gaps in the interview, and the review rules."""

import json
from datetime import timedelta

import pytest

from app.client_config import load_client
from app.clock import as_utc, now
from app.db import get_session
from app.llm import InterviewExtract
from app.models import Check, Reference
from app.workflow import _resume_plan, handle_reference_message, handle_vapi_event, record_simulated_outcome, run_due

from .harness import attempts, contacted, et, fires_at, local

RELIABILITY = "How reliable were they with attendance, callouts, and showing up ready for a shift?"


def _report(call_id: str, ended_reason: str, lines: list[tuple[str, str]] | None = None) -> dict:
    artifact = [{"role": role, "message": text, "secondsFromStart": float(i * 3)} for i, (role, text) in enumerate(lines or [])]
    return {"message": {"type": "end-of-call-report", "endedReason": ended_reason, "call": {"id": call_id}, "artifact": {"messages": artifact}}}


def _calling_dana(session, clock):
    """Dana says "now"; at 10:01 the scheduler places her call."""
    check, refs = contacted(session)
    dana = refs["Dana"]
    handle_reference_message(session, dana.ref_id, "now")
    clock.set(et(12, 9, 10, 1))
    run_due(session)
    session.expire_all()
    return check, refs, dana


def _last_call_id(session, ref_id):
    return attempts(session, ref_id)[-1].vapi_call_id


ENDINGS = [
    ("no-answer", "customer-did-not-answer"),
    ("busy", "customer-busy"),
    ("voicemail", "voicemail"),
    ("failed to connect", "twilio-failed-to-connect-call"),
]


@pytest.mark.parametrize("ended_reason", [reason for _, reason in ENDINGS], ids=[name for name, _ in ENDINGS])
def test_unanswered_call_retries_after_the_delay_then_gives_up(qa, clock, ended_reason):
    config = load_client("sunrise_staffing")
    with get_session() as session:
        check, refs, dana = _calling_dana(session, clock)
        handle_vapi_event(session, _report(_last_call_id(session, dana.ref_id), ended_reason))
        session.expire_all()
        retry_at = as_utc(session.get(Reference, dana.ref_id).scheduled_at)
        expected_retry = now() + timedelta(minutes=config.retry_delay_minutes)
        fired = fires_at(session, clock, dana.ref_id, retry_at)
        handle_vapi_event(session, _report(_last_call_id(session, dana.ref_id), ended_reason))
        clock.advance(hours=2)
        run_due(session)
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        row = session.get(Check, check.check_id)
        calls = len(attempts(session, dana.ref_id))
        qa(
            input=f"Dana's call ends {ended_reason}, twice (max_call_attempts {config.max_call_attempts}, retry {config.retry_delay_minutes} min)",
            expected=f"retry at {local(expected_retry)} exactly; then Dana unreachable, 2 calls total, check needs_review (not_enough_references) so an operator can Call again",
            actual=f"retry at {local(retry_at)} ({fired}); Dana {ref.status}; {calls} calls; check {row.state} ({row.state_reason})",
        )
        assert retry_at == expected_retry and fired == "exact"
        assert ref.status == "unreachable" and calls == config.max_call_attempts
        assert row.state == "needs_review" and row.state_reason == "not_enough_references"


def test_interrupted_call_resumes_with_only_the_remaining_questions(qa, clock):
    config = load_client("sunrise_staffing")
    lines = [("bot", "Hi Dana, thanks for taking the call."), ("bot", RELIABILITY), ("user", "Very reliable, she never missed a shift.")]
    with get_session() as session:
        check, refs, dana = _calling_dana(session, clock)
        handle_vapi_event(session, _report(_last_call_id(session, dana.ref_id), "customer-ended-call", lines))
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        first = attempts(session, dana.ref_id)[-1]
        plan = _resume_plan(session, ref, config)
        fired = fires_at(session, clock, dana.ref_id, as_utc(ref.scheduled_at)) if ref.scheduled_at else "not scheduled"
        qa(
            input="Dana hangs up after answering the reliability question",
            expected="attempt interrupted; call back on schedule; resume skips reliability and still asks rehire",
            actual=f"attempt {first.status}; callback {fired}; remaining {plan.remaining if plan else None}",
        )
        assert first.status == "interrupted" and fired == "exact"
        assert plan is not None and "reliability" not in plan.remaining and "rehire" in plan.remaining


def _no_llm_side_calls(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, **kwargs: [])
    monkeypatch.setattr("app.workflow.draft_narrative", lambda *args, **kwargs: "")


def test_call_that_ends_before_rehire_shows_the_gap_and_lowers_the_source_score(qa, clock, monkeypatch):
    extract = InterviewExtract(
        recalled_title="Registered Nurse",
        recalled_from="2024-02",
        recalled_to="2025-11",
        relationship_confirmed=True,
        supervisor_confirmed=True,
        would_rehire="unknown",
        answers={"reliability": "Very reliable, she never missed a shift."},
    )
    lines = [
        ("bot", "Hi Dana. Can you confirm you supervised Elena Park at Mercy General?"),
        ("user", "Yes, I was her charge nurse from February 2024 to November 2025."),
        ("bot", RELIABILITY),
        ("user", "Very reliable, she never missed a shift."),
        ("bot", "Thank you for your time. Goodbye."),
    ]
    with get_session() as session:
        check, refs, dana = _calling_dana(session, clock)
        record_simulated_outcome(session, refs["Chris"].ref_id, "strong")
        _no_llm_side_calls(monkeypatch)
        monkeypatch.setattr("app.llm.extract_interview_llm", lambda transcript, ids: extract)
        handle_vapi_event(session, _report(_last_call_id(session, dana.ref_id), "assistant-ended-call", lines))
        session.expire_all()
        row = session.get(Check, check.check_id)
        dana_row = next((item for item in (row.report or {}).get("references", []) if item["ref_id"] == dana.ref_id), {})
        qa(
            input="Dana's call closes after reliability; rehire never asked",
            expected="report row lists rehire as unanswered; source reasons carry a penalty for it; signal does not claim 'would rehire'",
            actual=f"check {row.state}; unanswered {dana_row.get('unanswered')}; source {dana_row.get('source_score')} {dana_row.get('source_reasons')}; signal {dana_row.get('candidate_signal')} {dana_row.get('signal_reasons')}",
        )
        assert dana_row.get("unanswered") == ["rehire"]
        assert any("required question not answered: rehire" in reason for reason in dana_row["source_reasons"])
        assert not any("would rehire" in reason for reason in dana_row["signal_reasons"])


# (case id, Dana's scenario, expected result, expected flag, protected words that must never be stored)
REVIEW_RULES = [
    ("identity mismatch", "identity", "review", "identity_mismatch"),
    ("date mismatch", "mismatch", "review", "dates_mismatch"),
    ("protected info mentioned", "protected", "clear", None),
]


@pytest.mark.parametrize("scenario,result,flag", [case[1:] for case in REVIEW_RULES], ids=[case[0] for case in REVIEW_RULES])
def test_review_rules(qa, scenario, result, flag):
    with get_session() as session:
        check, refs = contacted(session)
        record_simulated_outcome(session, refs["Dana"].ref_id, scenario)
        record_simulated_outcome(session, refs["Chris"].ref_id, "strong")
        session.expire_all()
        row = session.get(Check, check.check_id)
        stored = json.dumps(row.report or {}).lower()
        redactions = [item["category"] for item in (row.report or {}).get("redactions", [])]
        expected = f"completed; {result}" + (f"; flag {flag}" if flag else "; protected text redacted, never in the report")
        qa(
            input=f"Dana's call: {scenario}; Chris strong",
            expected=expected,
            actual=f"{row.state}; {row.overall_recommendation}; flags {row.flags}; redactions {redactions}",
        )
        assert row.state == "completed" and row.overall_recommendation == result
        if flag:
            assert flag in (row.flags or [])
        else:
            assert redactions and "medical leave" not in stored and "surgery" not in stored
