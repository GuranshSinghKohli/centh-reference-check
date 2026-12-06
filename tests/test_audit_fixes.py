"""Fixes from the audit of Dec 6: protected info and evidence in findings, and calls that could repeat or get stuck."""

from fastapi.testclient import TestClient
from sqlmodel import select

from app import llm
from app import workflow
from app.db import get_session
from app.main import app
from app.models import CallAttempt, Check, Event, Message, Reference
from app.report import locate_quote
from app.workflow import handle_inbound_sms, handle_reference_message, handle_vapi_event, record_simulated_outcome, run_due, start_call
from tests.qa.harness import Clock, attempts, contacted
from tests.test_chk_87a69062 import CALLS, _extract, _who, live  # noqa: F401
from tests.test_live_run_fixes import saturday  # noqa: F401


def _events(session, check_id: str, kind: str) -> list[Event]:
    return list(session.exec(select(Event).where(Event.check_id == check_id, Event.type == kind)).all())


def _completed(session, ref_id: str) -> CallAttempt:
    return session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id, CallAttempt.status == "completed")).one()


def _refs_by_name(session, check_id: str) -> dict[str, Reference]:
    return {ref.name: ref for ref in session.exec(select(Reference).where(Reference.check_id == check_id)).all()}


# ---- Findings: only the reference's words are evidence, and claims meet the same guardrail as quotes ----


def test_a_quote_of_the_agent_or_a_fragment_of_an_answer_is_not_evidence():
    chris = CALLS["chris"]
    assert locate_quote("Would you work with Elena Park again or rehire her into the same kind of role?", chris) is None
    assert locate_quote("would rehire", chris) is None, "two words lifted from 'Absolutely. I would rehire her.'"
    assert locate_quote("Yep", chris) is None
    assert locate_quote("Yep. Correct.", chris) == "Yep. Correct.", "a short answer counts as the whole answer"
    assert locate_quote("Absolutely. I would rehire her.", chris) == "Absolutely. I would rehire her."


def test_a_protected_claim_is_redacted_and_a_wholly_protected_one_is_dropped(live, monkeypatch):  # noqa: F811
    check_id = live()
    shifts = "2 extra night shifts when we both should stop."

    def extract(transcript, ids):
        name = _who(transcript)
        findings = [
            llm.FindingDraft(claim="She was out on medical leave in May.", quote=shifts, t_seconds=148.25),
            llm.FindingDraft(claim="She covered two extra night shifts. She was on medical leave before that.", quote=shifts, t_seconds=148.25),
        ] if name == "chris" else []
        return _extract(name).model_copy(update={"findings": findings})

    monkeypatch.setattr(llm, "extract_interview_llm", extract)
    assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200
    with get_session() as session:
        chris = _refs_by_name(session, check_id)["Chris Hale"]
        claims = [item["claim"] for item in _completed(session, chris.ref_id).structured_answers["findings"]]
        assert claims == ["She covered two extra night shifts. [redacted]"]
        report = session.get(Check, check_id).report
        assert "medical leave" not in str(report)


def test_findings_kept_from_the_last_score_are_checked_again_before_they_are_kept(live, monkeypatch):  # noqa: F811
    check_id = live()
    said = {"claim": "Covered two extra night shifts", "quote": "2 extra night shifts when we both should stop.", "t_seconds": 148.25, "sentiment": "positive"}
    invented = {"claim": "Was named employee of the year", "quote": "She was named employee of the year twice in a row.", "t_seconds": 150.0, "sentiment": "positive"}
    protected = {"claim": "Was on medical leave", "quote": "Absolutely. I would rehire her.", "t_seconds": 161.9, "sentiment": "neutral"}
    with get_session() as session:
        chris = _refs_by_name(session, check_id)["Chris Hale"]
        attempt = _completed(session, chris.ref_id)
        attempt.structured_answers = {**attempt.structured_answers, "findings": [said, invented, protected]}
        session.add(attempt)
        session.commit()
        chris_id = chris.ref_id
    monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: _extract(_who(transcript)))
    assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200
    with get_session() as session:
        kept = _completed(session, chris_id).structured_answers["findings"]
        assert [item["claim"] for item in kept] == ["Covered two extra night shifts"]


# ---- A reply cannot book a reference that is finished or on the call ----


def test_a_reply_from_a_finished_reference_changes_nothing(monkeypatch):
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, "now")
        record_simulated_outcome(session, dana.ref_id, "strong")
        session.expire_all()
        assert session.get(Reference, dana.ref_id).status == "completed"
        texts = len(session.exec(select(Message).where(Message.check_id == check.check_id, Message.direction == "outbound")).all())

        handle_inbound_sms(session, "+15555550199", f"tomorrow 2pm ref:{dana.ref_id}")
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        assert ref.status == "completed"
        assert len(session.exec(select(Message).where(Message.check_id == check.check_id, Message.direction == "outbound")).all()) == texts
        assert len(_events(session, check.check_id, "reference_reply_ignored")) == 1
        ref_id = dana.ref_id
    response = TestClient(app).post(f"/api/references/{ref_id}/reply", json={"body": "actually 4pm"})
    assert response.status_code == 409
    assert response.json()["detail"] == "Reply not applied: Dana Cole is completed"


def test_a_reply_during_the_call_does_not_book_a_second_call(monkeypatch):
    clock = Clock(monkeypatch)
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, "now")
        clock.advance(minutes=1)
        run_due(session)
        session.expire_all()
        booked = len(_events(session, check.check_id, "call_scheduled"))
        handle_reference_message(session, dana.ref_id, "actually tomorrow 2pm")
        clock.advance(minutes=5)
        run_due(session)
        session.expire_all()
        assert session.get(Reference, dana.ref_id).status == "calling"
        assert len(_events(session, check.check_id, "call_scheduled")) == booked
        assert len(attempts(session, dana.ref_id)) == 1


# ---- Calls: a lost webhook, a broken check, and two sessions starting the same call ----


def test_a_call_whose_report_never_comes_is_retried_after_the_timeout(monkeypatch):
    clock = Clock(monkeypatch)
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, "now")
        clock.advance(minutes=1)
        run_due(session)
        first = attempts(session, dana.ref_id)[0]
        clock.advance(minutes=29)
        run_due(session)
        session.expire_all()
        assert session.get(Reference, dana.ref_id).status == "calling", "a call may still be talking within the timeout"

        clock.advance(minutes=2)
        run_due(session)
        session.expire_all()
        lost = session.get(CallAttempt, first.id)
        ref = session.get(Reference, dana.ref_id)
        assert (lost.status, lost.ended_reason) == ("failed", "no_end_of_call_report")
        assert ref.status == "scheduled", "the normal retry rules take over"
        assert len(_events(session, check.check_id, "call_report_missing")) == 1

        report = {"message": {"type": "end-of-call-report", "endedReason": "customer-ended-call", "call": {"id": lost.vapi_call_id}, "artifact": {"messages": []}}}
        handle_vapi_event(session, report)
        session.expire_all()
        assert session.get(CallAttempt, first.id).status == "failed"
        assert len(_events(session, check.check_id, "late_end_of_call_report")) == 1


def test_calling_with_no_open_attempt_is_put_back_on_the_schedule(monkeypatch):
    with get_session() as session:
        check, refs = contacted(session)
        dana = session.get(Reference, refs["Dana"].ref_id)
        dana.status = "calling"
        session.add(dana)
        session.commit()
        run_due(session)
        session.expire_all()
        assert len(_events(session, check.check_id, "call_status_repaired")) == 1
        assert len(attempts(session, dana.ref_id)) == 1
        assert session.get(Reference, dana.ref_id).status == "calling"


def test_one_broken_check_does_not_stop_the_others_in_a_tick(monkeypatch):
    clock = Clock(monkeypatch)
    retried = []
    with get_session() as session:
        broken, _ = contacted(session, candidate_id="CAN-1002")
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, "now")
        clock.advance(minutes=1)
        real_refs = workflow._refs

        def refs_or_fail(session, check_id):
            if check_id == broken.check_id:
                raise RuntimeError("corrupt row")
            return real_refs(session, check_id)

        monkeypatch.setattr(workflow, "_refs", refs_or_fail)
        monkeypatch.setattr(workflow, "retry_pending", lambda session, endpoint_for: retried.append(True))
        run_due(session)
        session.expire_all()
        assert len(attempts(session, dana.ref_id)) == 1
        assert retried == [True]


def test_two_sessions_cannot_both_start_the_same_call(monkeypatch):
    with get_session() as first, get_session() as second:
        check, refs = contacted(first)
        dana_id = refs["Dana"].ref_id
        handle_reference_message(first, dana_id, "now")
        stale = second.get(Reference, dana_id)
        assert stale.status == "scheduled"
        assert start_call(first, dana_id, force=True) is not None
        assert start_call(second, dana_id, force=True) is None
    with get_session() as session:
        assert len(attempts(session, dana_id)) == 1
