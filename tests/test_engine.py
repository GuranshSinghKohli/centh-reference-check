import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import select

from app.client_config import load_client
from app.clock import now
from app.db import get_session
from app.models import AtsOutbox, CallAttempt, Candidate, Check, Event, Message, Reference
from app.report import keep_findings
from app.samples import sample_reply
from app.scoring import rollup, score_signal, score_source
from app.states import InvalidTransition, open_check, transition
from app.voice.prompt import build_assistant_prompt
from app.workflow import (
    handle_candidate_message,
    handle_reference_message,
    import_workbook,
    record_simulated_outcome,
)

ROOT = Path(__file__).resolve().parent.parent


def _messages(session, check_id):
    return session.exec(select(Message).where(Message.check_id == check_id)).all()


def _refs(session, check_id):
    return session.exec(select(Reference).where(Reference.check_id == check_id)).all()


def _check(session, client_id, candidate_id):
    return session.exec(
        select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)
    ).one()


def _id(session, client_id, candidate_id):
    return _check(session, client_id, candidate_id).check_id


def test_import_respects_stage_and_keeps_duplicate_names_apart():
    with get_session() as session:
        summary = import_workbook(session, "sunrise_staffing")
        assert summary["candidates"] == 30
        assert summary["skipped_stage"] == 7
        assert summary["checks_started"] == 23
        assert summary["needs_review"] == 0
        ids = {row.candidate_id for row in session.exec(select(Check)).all()}
        assert "CAN-1011" not in ids
        assert "CAN-1016" not in ids
        assert "CAN-1022" not in ids
        assert "CAN-1018" not in ids
        assert "CAN-1030" not in ids
        assert "CAN-1012" not in ids
        assert "CAN-1026" not in ids
        assert {"CAN-1007", "CAN-1008"} <= ids
        alexes = session.exec(select(Candidate).where(Candidate.last_name == "Morgan", Candidate.first_name == "Alex")).all()
        assert {row.candidate_id for row in alexes} == {"CAN-1007", "CAN-1008"}
        assert "missing_time_zone" in session.get(Candidate, "CAN-1006").import_issues
        assert "missing_email" in session.get(Candidate, "CAN-1009").import_issues
        assert _check(session, "sunrise_staffing", "CAN-1009").state == "awaiting_references"
        assert "missing_phone" in session.get(Candidate, "CAN-1010").import_issues
        missing = _check(session, "sunrise_staffing", "CAN-1010")
        assert missing.state == "awaiting_references"


def test_illegal_transition_writes_nothing_and_legal_ones_are_audited():
    with get_session() as session:
        check = Check(check_id="CHK-TEST0001", candidate_id="CAN-1001", client_id="sunrise_staffing", flags=[])
        open_check(session, check)
        with pytest.raises(InvalidTransition):
            transition(session, check, "completed", "skip")
        assert check.state == "awaiting_references"
        transition(session, check, "needs_review", "operator")
        session.commit()
        events = session.exec(select(Event).where(Event.check_id == check.check_id)).all()
        assert [event.payload["to"] for event in events] == ["awaiting_references", "needs_review"]


def test_source_score_math_and_rollup_keep_the_axes_separate():
    perfect = score_source(
        relationship_confirmed=True,
        claimed_from="2024-02",
        claimed_to="2025-11",
        recalled_from="2024-02",
        recalled_to="2025-11",
        claimed_title="Registered Nurse",
        recalled_title="RN",
        supervisor_confirmed=True,
        email_domain_matches_org=True,
        concrete_examples=2,
        equals_candidate_contact=False,
        reference_ring=False,
    )
    assert perfect.score == 100
    assert perfect.level == "high"
    missed = score_source(
        relationship_confirmed=True,
        claimed_from="2024-02",
        claimed_to="2025-11",
        recalled_from="2016-01",
        recalled_to="2018-06",
        claimed_title="Registered Nurse",
        recalled_title="Unit secretary",
        supervisor_confirmed=False,
        email_domain_matches_org=True,
        concrete_examples=1,
        equals_candidate_contact=False,
        reference_ring=False,
    )
    assert missed.dates_overlap is False
    assert missed.title_match is False
    assert missed.score == 35
    assert missed.level == "low"
    self_contact = score_source(
        relationship_confirmed=True,
        claimed_from="2024-02",
        claimed_to="2025-11",
        recalled_from="2024-02",
        recalled_to="2025-11",
        claimed_title="Registered Nurse",
        recalled_title="Registered Nurse",
        supervisor_confirmed=True,
        email_domain_matches_org=True,
        concrete_examples=2,
        equals_candidate_contact=True,
        reference_ring=True,
    )
    assert self_contact.score == 30
    assert any(reason.startswith("-40") for reason in self_contact.reasons)
    assert any(reason.startswith("-30") for reason in self_contact.reasons)
    signal, _ = score_signal(red_flags=["patient_safety"], would_rehire="no", mostly_generic=False)
    assert signal == "concerning"
    mixed, _ = score_signal(red_flags=[], would_rehire="hesitant", mostly_generic=True)
    assert mixed == "mixed"
    assert rollup(["high", "high"], ["positive", "concerning"]) == ("high", "concerning", "review")
    assert rollup(["high", "medium"], ["positive", "mixed"]) == ("medium", "mixed", "clear")
    assert rollup(["low"], ["positive"]) == ("low", "positive", "review")


def test_findings_without_a_quote_are_dropped():
    transcript = [{"t_seconds": 4, "speaker": "reference", "text": "She precepted a new hire in June."}]
    kept = keep_findings(
        [
            {"claim": "No evidence", "quote": "", "t_seconds": 4, "sentiment": "neutral"},
            {"claim": "Not in the call", "quote": "A sentence nobody said.", "t_seconds": 4, "sentiment": "neutral"},
            {"claim": "Precepted a new hire", "quote": "She precepted a new hire in June.", "t_seconds": 4, "sentiment": "positive"},
        ],
        transcript,
    )
    assert [item["claim"] for item in kept] == ["Precepted a new hire"]


def test_prompt_does_not_reveal_claims_and_questions_come_from_config():
    sunrise = load_client("sunrise_staffing")
    metro = load_client("metro_health_vms")
    prompt = build_assistant_prompt(sunrise, candidate_name="Elena Park", reference_name="Dana Cole")
    assert "Registered Nurse" not in prompt
    assert "2024" not in prompt
    assert "Mercy" not in prompt
    assert prompt.index("When did you work together") < prompt.index("How reliable")
    assert "patient safety" not in prompt.lower()
    metro_prompt = build_assistant_prompt(metro, candidate_name="Elena Park", reference_name="Dana Cole")
    assert "patient safety" in metro_prompt.lower()
    assert "2024" not in metro_prompt


def test_workflow_files_do_not_branch_on_client_name():
    for name in ("workflow.py", "scoring.py", "ats.py", "report.py", "voice/prompt.py"):
        text = (ROOT / "app" / name).read_text()
        assert "sunrise_staffing" not in text
        assert "metro_health" not in text


def test_rules_come_from_the_client_file():
    colleagues = "\n".join(
        [
            "Chris Hale | colleague | no | Registered Nurse | Mercy General | 2024-06 to 2025-09 | +1 202-555-0192 | chris.hale@mercygeneral.org",
            "Alex Kim | colleague | no | Registered Nurse | Mercy General | 2024-03 to 2025-08 | +1 202-555-0194 | alex.kim@mercygeneral.org",
        ]
    )
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        import_workbook(session, "metro_health_vms")
        handle_candidate_message(session, _id(session, "sunrise_staffing", "CAN-1001"), colleagues)
        handle_candidate_message(session, _id(session, "metro_health_vms", "CAN-1001"), colleagues)
        assert _check(session, "sunrise_staffing", "CAN-1001").state == "contacting_references"
        metro = _check(session, "metro_health_vms", "CAN-1001")
        assert metro.state == "awaiting_references"
        bodies = " ".join(message.body for message in _messages(session, metro.check_id))
        assert "supervisor" in bodies.lower()


def test_happy_path_is_clear_and_sms_stays_on_the_test_phone():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check_id = _id(session, "sunrise_staffing", "CAN-1001")
        handle_candidate_message(session, check_id, sample_reply(load_client("sunrise_staffing")))
        assert session.get(Check, check_id).state == "contacting_references"
        for ref in _refs(session, check_id):
            if ref.status == "contacted":
                handle_reference_message(session, ref.ref_id, "I'm free now")
        check = session.get(Check, check_id)
        assert check.state == "scheduled"
        for ref in _refs(session, check_id):
            if ref.status == "scheduled":
                delta = (ref.scheduled_at - now()).total_seconds()
                assert 50 <= delta <= 70
                record_simulated_outcome(session, ref.ref_id, "strong")
        check = session.get(Check, check_id)
        assert check.state == "completed"
        assert check.source_confidence == "high"
        assert check.candidate_signal == "positive"
        assert check.overall_recommendation == "clear"
        assert check.report["findings"]
        assert all(item["quote"] for item in check.report["findings"])
        outbound = [message for message in _messages(session, check_id) if message.direction == "outbound"]
        assert outbound
        assert {message.address_sent_to for message in outbound} == {"+15555550199"}
        assert any("202-555-0100" in (message.intended_address or "") for message in outbound)
        progress = [message.body for message in outbound if "references complete" in message.body]
        assert any(body.startswith("1 of 2") for body in progress)
        assert any(body.startswith("2 of 2") for body in progress)
        outbox = session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check_id)).all()
        assert outbox[-1].event == "completed"
        assert outbox[-1].payload["entity"] == "Candidate"
        assert outbox[-1].payload["id"] == "CAN-1001"
        assert outbox[-1].delivered is True


def test_concerning_signal_reviews_even_when_the_source_is_strong():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check_id = _id(session, "sunrise_staffing", "CAN-1002")
        handle_candidate_message(session, check_id, sample_reply(load_client("sunrise_staffing")))
        refs = [ref for ref in _refs(session, check_id) if ref.status == "contacted"]
        handle_reference_message(session, refs[0].ref_id, "I'm free now")
        handle_reference_message(session, refs[1].ref_id, "I'm free now")
        record_simulated_outcome(session, refs[0].ref_id, "strong")
        record_simulated_outcome(session, refs[1].ref_id, "concerning")
        check = session.get(Check, check_id)
        assert check.source_confidence == "high"
        assert check.candidate_signal == "concerning"
        assert check.overall_recommendation == "review"


def test_mismatch_lowers_source_and_protected_text_is_not_stored():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        mismatch_id = _id(session, "sunrise_staffing", "CAN-1003")
        protected_id = _id(session, "sunrise_staffing", "CAN-1004")
        config = load_client("sunrise_staffing")
        for check_id in (mismatch_id, protected_id):
            handle_candidate_message(session, check_id, sample_reply(config))
            for ref in _refs(session, check_id):
                if ref.status == "contacted":
                    handle_reference_message(session, ref.ref_id, "Wednesday at 11:00")
        for ref in _refs(session, mismatch_id):
            if ref.status == "scheduled":
                record_simulated_outcome(session, ref.ref_id, "mismatch")
        mismatch = session.get(Check, mismatch_id)
        assert mismatch.overall_recommendation == "review"
        assert mismatch.source_confidence == "low"
        blob = json.dumps(mismatch.report)
        assert "2016" in blob
        assert "unit secretary" in blob.lower()

        for ref in _refs(session, protected_id):
            if ref.status == "scheduled":
                record_simulated_outcome(session, ref.ref_id, "protected")
        protected = session.get(Check, protected_id)
        dumped = json.dumps(protected.report)
        assert "surgery" not in dumped.lower()
        assert "medical leave" not in dumped.lower()
        assert any(item["category"] == "medical" for item in protected.report["redactions"])
        attempts = session.exec(select(CallAttempt)).all()
        transcript_text = json.dumps([attempt.transcript for attempt in attempts if attempt.transcript])
        assert "surgery" not in transcript_text.lower()
        events = session.exec(select(Event).where(Event.check_id == protected_id, Event.type == "redaction")).all()
        assert events
        assert "quote" not in events[0].payload
        assert "text" not in events[0].payload


def test_call_me_now_outside_the_window_waits_for_monday():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        check_id = _id(session, "sunrise_staffing", "CAN-1001")
        handle_candidate_message(session, check_id, sample_reply(load_client("sunrise_staffing")))
        ref = next(ref for ref in _refs(session, check_id) if ref.status == "contacted")
        import os

        os.environ["REFCHECK_NOW"] = "2026-12-05T15:00:00+00:00"
        try:
            handle_reference_message(session, ref.ref_id, "I'm free now")
        finally:
            os.environ["REFCHECK_NOW"] = "2026-12-09T15:00:00+00:00"
        ref = session.get(Reference, ref.ref_id)
        scheduled = ref.scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
        assert scheduled == datetime(2026, 12, 7, 14, 0)
        assert session.get(Check, check_id).state == "contacting_references"


def test_metro_completion_uses_the_vms_payload():
    with get_session() as session:
        import_workbook(session, "metro_health_vms")
        check_id = _id(session, "metro_health_vms", "CAN-1001")
        handle_candidate_message(session, check_id, sample_reply(load_client("metro_health_vms")))
        refs = [ref for ref in _refs(session, check_id) if ref.status == "contacted"]
        assert len(refs) == 3
        assert any(ref.is_supervisor for ref in refs)
        for ref in refs:
            handle_reference_message(session, ref.ref_id, "I'm free now")
        for ref in _refs(session, check_id):
            if ref.status == "scheduled":
                record_simulated_outcome(session, ref.ref_id, "strong")
        check = session.get(Check, check_id)
        assert check.state == "completed"
        outbox = session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check_id, AtsOutbox.event == "completed")).one()
        assert outbox.payload["vendor"] == "centh"
        assert outbox.payload["workerId"] == "CAN-1001"
        assert "compliance" in outbox.payload


def test_reference_ring_is_penalized_across_candidates():
    shared = "\n".join(
        [
            "Dana Cole | former supervisor | yes | Registered Nurse | Mercy General | 2024-02 to 2025-11 | +1 202-555-0191 | dana.cole@mercygeneral.org",
            "Chris Hale | colleague | no | Registered Nurse | Mercy General | 2024-06 to 2025-09 | +1 202-555-0192 | chris.hale@mercygeneral.org",
        ]
    )
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        for check_id in (_id(session, "sunrise_staffing", "CAN-1001"), _id(session, "sunrise_staffing", "CAN-1002")):
            handle_candidate_message(session, check_id, shared)
        for check_id in (_id(session, "sunrise_staffing", "CAN-1001"), _id(session, "sunrise_staffing", "CAN-1002")):
            for ref in _refs(session, check_id):
                if ref.status == "contacted":
                    handle_reference_message(session, ref.ref_id, "I'm free now")
        for check_id in (_id(session, "sunrise_staffing", "CAN-1001"), _id(session, "sunrise_staffing", "CAN-1002")):
            for ref in _refs(session, check_id):
                if ref.status == "scheduled":
                    record_simulated_outcome(session, ref.ref_id, "strong")
        second = _check(session, "sunrise_staffing", "CAN-1002")
        assert "reference_ring" in second.flags
        reasons = " ".join(reason for row in second.report["references"] for reason in row["source_reasons"])
        assert "-30" in reasons


def test_a_reference_ring_sends_the_check_to_review_with_a_reason():
    shared = "\n".join(
        [
            "Dana Cole | former supervisor | yes | Registered Nurse | Mercy General | 2024-02 to 2025-11 | +1 202-555-0191 | dana.cole@mercygeneral.org",
            "Chris Hale | colleague | no | Registered Nurse | Mercy General | 2024-06 to 2025-09 | +1 202-555-0192 | chris.hale@mercygeneral.org",
        ]
    )
    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        for candidate_id in ("CAN-1001", "CAN-1002"):
            check_id = _id(session, "sunrise_staffing", candidate_id)
            handle_candidate_message(session, check_id, shared)
            for ref in _refs(session, check_id):
                handle_reference_message(session, ref.ref_id, "I'm free now")
            for ref in _refs(session, check_id):
                if ref.status == "scheduled":
                    record_simulated_outcome(session, ref.ref_id, "strong")
        second = _check(session, "sunrise_staffing", "CAN-1002")
        assert second.source_confidence != "low"
        assert second.overall_recommendation == "review"
        assert any("also used by another candidate's reference" in reason for reason in second.report["reasons"])


def test_dashboard_renders_a_check():
    from fastapi.testclient import TestClient

    from app.main import app

    with get_session() as session:
        import_workbook(session, "sunrise_staffing")
        missing_id = _id(session, "sunrise_staffing", "CAN-1010")
    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "CAN-1001" in home.text
        assert "CAN-1010" in home.text
        detail = client.get(f"/checks/{missing_id}")
        assert detail.status_code == 200
        assert "missing_phone" in detail.text
        assert "outbound · email · candidate" in detail.text
        clients = client.get("/clients")
        assert clients.status_code == 200
        assert "Metro Health VMS" in clients.text
        assert "Sunrise Staffing" in clients.text
