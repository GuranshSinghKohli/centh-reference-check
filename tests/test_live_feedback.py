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
        handle_vapi_event(session, {"message": {"type": "end-of-call-report", "endedReason": "assistant-ended-call", "call": {"id": "vapi-1"}, "artifact": {"messages": payload}}})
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
        findings=[llm.FindingDraft(claim="The Senth assistant confirmed the relationship.", quote="Yes, I supervised her.", t_seconds=3.0)],
    )
    with get_session() as session:
        check, (chris, dana) = _refs(session)
        live_call(session, dana, [("bot", "Hi Dana, this is an AI assistant from Senth."), ("user", "Yes, I supervised her.")], extract)
        attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == dana.ref_id)).one()
        finding = attempt.structured_answers["findings"][0]
        assert finding["claim"] == "The Centh assistant confirmed the relationship."
        assert finding["quote"] == "Yes, I supervised her."


# ---- 2. The reference's own title is not the candidate's claim ----

LIVE_REPLY = (
    "1) Dana Cole, charge nurse (my supervisor) at Mercy General, Feb 2024 to Nov 2025, 202-555-7311, dana@mercygeneral.org\n"
    "2) Chris Hale, coworker on 4 West, same hospital, Jun 2024 to Sep 2025, 202-555-7411"
)


def _as_the_live_model_read_it():
    return llm.ExtractedReferenceList(
        references=[
            llm.ExtractedReference(name="Dana Cole", phone="202-555-7311", email="dana@mercygeneral.org", relationship="", is_supervisor=True, organization="Mercy General", claimed_title="charge nurse", claimed_from="Feb 2024", claimed_to="Nov 2025"),
            llm.ExtractedReference(name="Chris Hale", phone="202-555-7411", relationship="coworker", organization="Mercy General", unit="4 West", claimed_from="Jun 2024", claimed_to="Sep 2025"),
        ]
    )


def test_supervisor_title_in_the_reply_becomes_the_references_own_title():
    from app.workflow import reference_roles

    roles = reference_roles(LIVE_REPLY, "Dana Cole")
    assert roles == {"relationship": "supervisor", "reference_title": "charge nurse", "is_supervisor": True}
    assert reference_roles(LIVE_REPLY, "Chris Hale") == {"relationship": "coworker", "reference_title": None, "is_supervisor": False}


def test_live_reply_stores_relationship_title_and_supervisor_correctly(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "extract_references_llm", lambda body: _as_the_live_model_read_it())
    with get_session() as session:
        check, (chris, dana) = _refs(session, reply=LIVE_REPLY)
        assert (dana.relationship, dana.reference_title, dana.is_supervisor) == ("supervisor", "charge nurse", True)
        assert dana.claimed_title is None
        assert (chris.relationship, chris.reference_title, chris.is_supervisor, chris.unit) == ("coworker", None, False, "4 West")
        assert chris.claimed_title is None


def test_extraction_prompt_separates_the_references_title_from_the_candidates():
    from app.llm import extract_references_llm
    import inspect

    source = inspect.getsource(extract_references_llm)
    assert "reference_title" in source and "claimed_title" in source
    assert "reference_title" in llm.ExtractedReference.model_fields


# ---- 4. Reference ring shows who else used the contact ----

SHARED = "Dana Cole | supervisor | yes | | Mercy General | Feb 2024 - Nov 2025 | 202-555-7311 | dana@mercygeneral.org"


def _check_with_reply(session, candidate_id, reply):
    import_workbook(session, "sunrise_staffing", only={candidate_id})
    check = session.exec(select(Check).where(Check.candidate_id == candidate_id)).one()
    handle_candidate_message(session, check.check_id, reply)
    return check


def test_ring_lists_the_other_checks_that_used_the_same_contact():
    from app.workflow import contact_matches

    with get_session() as session:
        first = _check_with_reply(session, "CAN-1001", SHARED)
        second = _check_with_reply(session, "CAN-1002", SHARED)
        assert "reference_ring" in second.flags
        ref = session.exec(select(Reference).where(Reference.check_id == second.check_id)).one()
        matches = contact_matches(session, ref)
        assert [(m["check_id"], m["candidate_id"], m["matched"]) for m in matches] == [(first.check_id, "CAN-1001", "phone and email")]
        assert matches[0]["candidate_name"]


def test_desk_links_to_the_other_check_in_the_ring():
    with get_session() as session:
        first = _check_with_reply(session, "CAN-1001", SHARED)
        second = _check_with_reply(session, "CAN-1002", SHARED)
        first_id, second_id = first.check_id, second.check_id
        other_name = session.get(__import__("app.models", fromlist=["Candidate"]).Candidate, "CAN-1001")
        other_name = f"{other_name.first_name} {other_name.last_name}"
    client = TestClient(app)
    html = client.get(f"/checks/{second_id}").text
    assert "Same contact used by" in html
    assert f'href="/checks/{first_id}"' in html
    assert other_name in html
    assert f'href="/checks/{second_id}"' in client.get(f"/checks/{first_id}").text


# ---- 5a. Routing codes hidden in SMS unless SHOW_ROUTING_CODES=1 ----


def _sms_bodies(session, check_id):
    from app.models import Message

    return [m.body for m in session.exec(select(Message).where(Message.check_id == check_id, Message.direction == "outbound", Message.channel == "sms")).all()]


def test_sms_hides_routing_codes_by_default():
    with get_session() as session:
        check, refs = _refs(session)
        bodies = _sms_bodies(session, check.check_id)
        assert len(bodies) >= 3
        assert not [body for body in bodies if "check:" in body or "ref:" in body or "Keep this code" in body]


def test_show_routing_codes_puts_them_back(monkeypatch):
    monkeypatch.setenv("SHOW_ROUTING_CODES", "1")
    with get_session() as session:
        check, refs = _refs(session)
        bodies = _sms_bodies(session, check.check_id)
        assert any(f"check:{check.check_id}" in body for body in bodies)
        assert any(f"ref:{refs[0].ref_id}" in body for body in bodies)


def test_reply_without_a_code_still_reaches_the_right_check():
    from app.workflow import handle_inbound_sms

    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
        assert "check:" not in _sms_bodies(session, check.check_id)[0]
        handle_inbound_sms(session, "+15555550199", sample_reply(SUNRISE, "CAN-1001"))
        assert len(session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()) == 2


# ---- 5b. Follow-ups in plain language ----

ONE_REF = "Chris Hale | coworker | no | | Mercy General | | 202-555-7411"


def test_missing_info_follow_up_is_plain_language():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
        handle_candidate_message(session, check.check_id, ONE_REF)
        follow_up = _sms_bodies(session, check.check_id)[-1]
    assert "|" not in follow_up and "YYYY" not in follow_up
    assert "1 of the 2 references" in follow_up
    assert ("someone who supervised you" in follow_up) == SUNRISE.require_supervisor
    assert "For Chris Hale, please add the months you worked together." in follow_up
    assert "phone number" in follow_up


def test_time_zone_acknowledgement_and_first_ask_are_plain_language():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
        handle_candidate_message(session, check.check_id, "I'm on Eastern time")
        first, ack = _sms_bodies(session, check.check_id)[0], _sms_bodies(session, check.check_id)[-1]
    for body in (first, ack):
        assert "|" not in body and "YYYY" not in body
        assert "phone number" in body
    assert "Eastern" in ack
    assert "For example: Dana Cole (my former supervisor) at Mercy General, Feb 2024 to Nov 2025" in first


# ---- 5c. Narrative: full name, at most five factual sentences ----


def _sentences(text):
    import re

    return [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]


def _busy_report():
    return {
        "overall_recommendation": "review",
        "source_confidence": "low",
        "candidate_signal": "mixed",
        "reasons": ["Dana Cole is a low-confidence source", "Chris Hale gave a concerning signal (reliability concern)", "a third reason"],
        "findings": [{"claim": f"Confirmed fact number {i}.", "t_seconds": float(i * 65), "quote": "q", "ref_name": "Dana Cole"} for i in range(1, 8)],
        "redactions": [{"category": "medical", "t_seconds": 3.0}],
        "references": [{"name": "Dana Cole", "organization": "Mercy General"}],
    }


def _priya():
    from app.models import Candidate

    return Candidate(candidate_id="CAN-1001", first_name="Priya", last_name="Shah")


def test_local_narrative_uses_full_name_and_at_most_five_sentences():
    from app.report import draft_narrative

    text = draft_narrative(_priya(), _busy_report())
    assert text.startswith("Priya Shah ")
    assert len(_sentences(text)) <= 5
    assert "Dana Cole is a low-confidence source" in text


def test_model_narrative_is_trimmed_to_five_sentences(monkeypatch):
    from app.report import draft_narrative

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    long = " ".join(["Priya Shah finished reference checks with a review recommendation."] + [f"Dana Cole confirmed fact number {i}." for i in range(1, 8)])
    monkeypatch.setattr(llm, "draft_narrative_llm", lambda packet: long)
    text = draft_narrative(_priya(), _busy_report(), {"Dana Cole"})
    assert len(_sentences(text)) == 5
    assert text.startswith("Priya Shah finished reference checks with a review recommendation.")


def test_local_narrative_cites_each_claim_from_a_quoted_finding():
    from app.report import draft_narrative

    sentences = _sentences(draft_narrative(_priya(), _busy_report()))
    assert sentences[2:] == [
        "Dana Cole at 01:05: confirmed fact number 1.",
        "Dana Cole at 02:10: confirmed fact number 2.",
        "Dana Cole at 03:15: confirmed fact number 3.",
    ]
    assert not any("redacted" in sentence or "keeps" in sentence for sentence in sentences)


def test_local_narrative_says_when_no_finding_was_quoted():
    """A concern with no quote is not stated; a clean report says nothing was raised rather than sounding like a failure."""
    from app.report import draft_narrative

    text = draft_narrative(_priya(), {**_busy_report(), "findings": []})
    assert _sentences(text)[-1] == "No concern was backed by a transcript quote."
    clean = {**_busy_report(), "findings": [], "reasons": [], "candidate_signal": "positive", "overall_recommendation": "clear", "source_confidence": "high"}
    assert _sentences(draft_narrative(_priya(), clean))[-1] == "No concerns were raised."


def test_model_narrative_with_a_claim_no_finding_supports_is_replaced(monkeypatch):
    from app.report import draft_narrative

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    invented = "Priya Shah finished reference checks with a review recommendation. Dana Cole called her the best nurse on the floor."
    monkeypatch.setattr(llm, "draft_narrative_llm", lambda packet: invented)
    text = draft_narrative(_priya(), _busy_report(), {"Dana Cole"})
    assert "best nurse" not in text
    assert text.startswith("Priya Shah (CAN-1001)")


def test_narrative_prompt_asks_for_at_most_five_factual_sentences():
    import inspect

    source = inspect.getsource(llm.draft_narrative_llm)
    assert "at most five" in source and "full name" in source
    assert "restates one listed finding" in source


# ---- 5d. Source score as a percentage of achievable points ----


def test_percent_of_achievable_points():
    from app.scoring import percent_of_achievable

    assert percent_of_achievable(70, 85) == 82
    assert percent_of_achievable(100, 100) == 100
    assert percent_of_achievable(0, 85) == 0
    assert percent_of_achievable(50, None) == 50


def test_desk_and_report_show_source_score_as_percent_of_achievable(live_call, monkeypatch):
    from app.models import ReferenceAssessment
    from app.workflow import _assemble_report

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "extract_references_llm", lambda body: _as_the_live_model_read_it())
    extract = llm.InterviewExtract(relationship_confirmed=True, supervisor_confirmed=True, recalled_title="staff RN", recalled_from="March 2024", recalled_to="October 2025")
    with get_session() as session:
        check, (chris, dana) = _refs(session, reply=LIVE_REPLY)
        live_call(session, dana, [("bot", "What was her title?"), ("user", "She was a staff RN.")], extract)
        assessment = session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == dana.ref_id)).one()
        assert assessment.source_achievable == 85
        percent = round(assessment.source_score * 100 / 85)
        refs = session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()
        row = next(row for row in _assemble_report(session, check, SUNRISE, refs)["references"] if row["name"] == "Dana Cole")
        assert (row["source_achievable"], row["source_percent"]) == (85, percent)
        check_id, score = check.check_id, assessment.source_score
    html = TestClient(app).get(f"/checks/{check_id}").text
    assert f"{score}/100" in html
    assert f"{percent}% of {85} achievable" in html


# ---- 3. Title rule compares the recalled title with the candidate's own claim ----


def _score(**overrides):
    from app.scoring import score_source

    values = dict(
        relationship_confirmed=True, claimed_from="Feb 2024", claimed_to="Nov 2025", recalled_from="March 2024",
        recalled_to="October 2025", claimed_title=None, recalled_title="staff RN", supervisor_confirmed=True,
        email_domain_matches_org=True, concrete_examples=2, equals_candidate_contact=False, reference_ring=False,
    )
    return score_source(**{**values, **overrides})


def test_title_rule_is_not_applicable_when_the_candidate_claimed_no_title():
    result = _score(claimed_title=None, recalled_title="staff RN")
    assert result.title_status == "not_applicable"
    assert result.title_match is None
    assert result.score == 85 and result.achievable == 85
    assert "title check not applicable: the candidate claimed no title (15 points excluded)" in result.reasons
    assert not any("could not recall" in reason or "title does not match" in reason for reason in result.reasons)


def test_not_applicable_title_still_penalises_unrecalled_dates_only():
    result = _score(claimed_title=None, recalled_title=None, recalled_from=None, recalled_to=None)
    assert result.title_status == "not_applicable"
    assert "-20 could not recall dates" in result.reasons
    assert result.score == 20 + 15 + 15 + 15 - 20


def test_recalled_title_for_the_candidate_matches_the_candidates_claim():
    matched = _score(claimed_title="Staff RN", recalled_title="staff RN")
    assert (matched.title_status, matched.title_match, matched.score, matched.achievable) == ("match", True, 100, 100)
    missed = _score(claimed_title="Staff RN", recalled_title="nurse technician")
    assert (missed.title_status, missed.title_match, missed.score) == ("mismatch", False, 85)
    unrecalled = _score(claimed_title="Staff RN", recalled_title=None)
    assert unrecalled.title_status == "not_recalled"
    assert "-20 could not recall dates or title" in unrecalled.reasons


def test_desk_breakdown_shows_title_rule_not_applicable(live_call, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "extract_references_llm", lambda body: _as_the_live_model_read_it())
    extract = llm.InterviewExtract(relationship_confirmed=True, supervisor_confirmed=True, recalled_title="staff RN", recalled_from="March 2024", recalled_to="October 2025")
    with get_session() as session:
        check, (chris, dana) = _refs(session, reply=LIVE_REPLY)
        live_call(session, dana, [("bot", "What was her title?"), ("user", "She was a staff RN.")], extract)
        check_id = check.check_id
    html = TestClient(app).get(f"/checks/{check_id}").text
    assert "title check not applicable: the candidate claimed no title (15 points excluded)" in html
    assert "recalled title matches" not in html
    with get_session() as session:
        from app.workflow import _assemble_report

        stored = session.get(Check, check_id)
        refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
        row = next(row for row in _assemble_report(session, stored, SUNRISE, refs)["references"] if row["name"] == "Dana Cole")
        assert (row["title_match"], row["title_check"]) == (None, "not applicable")


# ---- Dashboard JSON API carries every change above ----


def _api_reference(check_id, name):
    body = TestClient(app).get(f"/api/checks/{check_id}").json()
    return body, next(ref for ref in body["references"] if ref["name"] == name)


def test_api_transcript_shows_centh_while_the_raw_transcript_is_kept_and_the_agents_words_are_not_evidence(live_call):
    extract = llm.InterviewExtract(
        relationship_confirmed=True,
        findings=[llm.FindingDraft(claim="Confirmed the relationship.", quote="Hi Dana, this is an AI assistant from Synth, calling for Sunrise Staffing.", t_seconds=0.0)],
    )
    with get_session() as session:
        check, (chris, dana) = _refs(session)
        live_call(session, dana, [("bot", "Hi Dana, this is an AI assistant from Synth, calling for Sunrise Staffing."), ("user", "Oh, Synth? Yes, I supervised her.")], extract)
        check_id, ref_id = check.check_id, dana.ref_id
    body, ref = _api_reference(check_id, "Dana Cole")
    assert ref["transcript"][0]["text"] == "Hi Dana, this is an AI assistant from Centh, calling for Sunrise Staffing."
    assert ref["transcript"][1]["text"] == "Oh, Synth? Yes, I supervised her."
    assert [item["quote"] for item in body["findings"] if item["ref_id"] == ref_id] == [], "a finding quoting the agent's own line is dropped"
    with get_session() as session:
        stored = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id)).one().transcript
        assert stored[0]["text"] == "Hi Dana, this is an AI assistant from Synth, calling for Sunrise Staffing."


def test_api_reference_carries_its_own_title_and_the_title_rule_not_applicable(live_call, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "extract_references_llm", lambda body: _as_the_live_model_read_it())
    extract = llm.InterviewExtract(relationship_confirmed=True, supervisor_confirmed=True, recalled_title="staff RN", recalled_from="March 2024", recalled_to="October 2025")
    with get_session() as session:
        check, (chris, dana) = _refs(session, reply=LIVE_REPLY)
        live_call(session, dana, [("bot", "What was her title?"), ("user", "She was a staff RN.")], extract)
        check_id = check.check_id
    _, ref = _api_reference(check_id, "Dana Cole")
    assert (ref["relationship"], ref["reference_title"], ref["is_supervisor"], ref["claimed_title"]) == ("supervisor", "charge nurse", True, None)
    title = next(rule for rule in ref["assessment"]["breakdown"] if rule["id"] == "title")
    assert (title["status"], title["possible"], title["note"]) == ("not_applicable", 0, "the candidate claimed no title")
    assert ref["assessment"]["source_achievable"] == 85


def test_api_ring_links_each_check_to_the_other():
    with get_session() as session:
        first = _check_with_reply(session, "CAN-1001", SHARED)
        second = _check_with_reply(session, "CAN-1002", SHARED)
        first_id, second_id = first.check_id, second.check_id
    _, ref = _api_reference(second_id, "Dana Cole")
    assert [(link["check_id"], link["candidate_id"], link["matched"]) for link in ref["ring"]] == [(first_id, "CAN-1001", "phone and email")]
    assert ref["ring"][0]["candidate_name"] and ref["ring"][0]["used_as"] == "reference"
    _, other = _api_reference(first_id, "Dana Cole")
    assert [link["check_id"] for link in other["ring"]] == [second_id]
