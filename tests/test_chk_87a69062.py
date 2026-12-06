"""Live check CHK-87A69062 (Sunrise, Elena Park): good calls, wrong scores.

The call fixtures are the transcripts exactly as Vapi delivered them, before redaction. The extract fixtures are the
live extraction as stored; the examples list, which was not stored, comes from re-running the same extraction.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import llm
from app.db import get_session
from app.main import app
from app.models import AtsOutbox, CallAttempt, Check, Event, Message, Reference, ReferenceAssessment
from app.scenarios import LIVE_DF033AE4_REPLY
from app.scoring import score_breakdown
from app.workflow import handle_candidate_message, handle_reference_message, handle_vapi_event, import_workbook, start_call, start_check
from tests.test_live_run_fixes import saturday  # noqa: F401

FIXTURES = Path(__file__).parent / "fixtures"
CALLS = {name: json.loads((FIXTURES / f"chk_87a69062_{name}_call.json").read_text()) for name in ("dana", "chris")}
NAMES = {"dana": "Dana Cole", "chris": "Chris Hale"}
# What the transcriber wrote for "Did you supervise Elena Park?"; the references say they answered
# "I was her charge nurse, her supervisor".
GARBLED = {"dana": "I was on time to provide you.", "chris": "No. I was the 1 to go by some"}
SAID = "I was her charge nurse, her supervisor."


def _extract(name: str) -> llm.InterviewExtract:
    data = json.loads((FIXTURES / f"chk_87a69062_{name}_extract.json").read_text())
    data.pop("_source")
    return llm.InterviewExtract.model_validate(data)


def _as_said(name: str) -> list[dict]:
    return [{**line, "text": SAID} if line["text"] == GARBLED[name] else line for line in CALLS[name]]


def _report(call_id: str, transcript: list[dict]) -> dict:
    messages = [{"role": "bot" if line["speaker"] == "agent" else "user", "message": line["text"], "secondsFromStart": line["t_seconds"]} for line in transcript]
    return {"message": {"type": "end-of-call-report", "endedReason": "assistant-ended-call", "call": {"id": call_id}, "artifact": {"messages": messages}}}


def _who(transcript: list[dict]) -> str:
    return "chris" if "Chris Hale" in transcript[0]["text"] else "dana"


@pytest.fixture
def live(saturday, monkeypatch):  # noqa: F811
    """Collect the references as the live check stored them, then take both calls through the live end-of-call path."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr("app.guardrail._llm_hits", lambda transcript: [])
    monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: _extract(_who(transcript)))

    def run(calls=CALLS) -> str:
        with get_session() as session:
            import_workbook(session, "sunrise_staffing", only=set())
            check = start_check(session, "sunrise_staffing", "CAN-1001")
            handle_candidate_message(session, check.check_id, LIVE_DF033AE4_REPLY)
            refs = session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()
            for ref in refs:
                handle_reference_message(session, ref.ref_id, "I'm free now")
            monkeypatch.setenv("MESSAGING_MODE", "live")
            for index, name in enumerate(("chris", "dana"), start=1):
                ref = next(ref for ref in refs if ref.name == NAMES[name])
                start_call(session, ref.ref_id, force=True)
                handle_vapi_event(session, _report(f"vapi-{index}", calls[name]))
            return check.check_id

    return run


def _row(check: Check, name: str) -> dict:
    return next(row for row in check.report["references"] if row["name"] == name)


def _points(check: Check, name: str, rule: str) -> str:
    item = next(item for item in score_breakdown(_row(check, name)["source_reasons"]) if item["id"] == rule)
    return f"{item['earned']}/{item['possible']}"


# ---- The live check, replayed ----


def test_the_live_calls_now_score_examples_and_chris_name_and_clear(live):
    check_id = live()
    with get_session() as session:
        check = session.get(Check, check_id)
        assert check.state == "completed"
        for name in NAMES.values():
            assert _points(check, name, "examples") == "15/15", name
            assert _row(check, name)["source_level"] == "high", name
        assert _row(check, "Chris Hale")["name_status"] == "confirmed"
        assert (check.source_confidence, check.candidate_signal, check.overall_recommendation) == ("high", "positive", "clear")


def test_the_transcribed_supervision_answers_do_not_say_it_so_they_are_not_credited(live):
    """The transcriber lost the words: crediting supervision here would score something nobody can read in the call."""
    from app.supervision import supervision_said

    for name in NAMES:
        assert supervision_said(CALLS[name]) is None
    check_id = live()
    with get_session() as session:
        check = session.get(Check, check_id)
        assert {_points(check, name, "supervisor") for name in NAMES.values()} == {"0/15"}


def test_with_the_words_they_said_supervisor_is_15_of_15_for_both(live):
    check_id = live({name: _as_said(name) for name in NAMES})
    with get_session() as session:
        check = session.get(Check, check_id)
        for name in NAMES.values():
            assert _points(check, name, "supervisor") == "15/15", name
            assert _points(check, name, "examples") == "15/15", name
            assert _row(check, name)["source_level"] == "high", name
        assert _row(check, "Chris Hale")["name_status"] == "confirmed"
        assert check.overall_recommendation == "clear"


# ---- 1. Supervisor: said plainly, it counts whatever the model returned ----


@pytest.mark.parametrize("reply, said", [
    ("I was her charge nurse, her supervisor.", True),
    ("I was her supervisor.", True),
    ("I supervised her.", True),
    ("I was the charge nurse over her.", True),
    ("She reported to me.", True),
    ("Yes, I did.", True),
    ("No, someone else supervised her.", False),
    ("I wasn't her supervisor.", False),
    ("No.", False),
    ("I was on time to provide you.", None),
])
def test_supervision_phrases(reply, said):
    from app.supervision import supervision_said

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "Did you supervise Elena Park, or did someone else?"},
        {"t_seconds": 2, "speaker": "reference", "text": reply},
    ]
    assert supervision_said(transcript) is said


def test_the_examples_question_mentioning_a_supervisor_is_not_the_supervision_question():
    from app.supervision import supervision_said

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "Could you share a concrete situation with other staff or a supervisor?"},
        {"t_seconds": 2, "speaker": "reference", "text": "Yeah. A patient went into rapid response."},
    ]
    assert supervision_said(transcript) is None


def test_the_agent_confirms_an_unclear_supervision_answer_and_the_transcriber_is_told_the_words(monkeypatch):
    from app.client_config import load_client
    from app.voice.prompt import build_assistant_prompt
    from app.voice.vapi import transcriber_config

    prompt = build_assistant_prompt(load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole")
    assert "Just to confirm, were you Elena Park's supervisor? A yes or no is fine." in prompt
    monkeypatch.delenv("VAPI_TRANSCRIBER_MODEL", raising=False)
    assert {"supervisor", "charge nurse", "supervised", "med-surg", "rehire"} <= set(transcriber_config(["Elena Park"])["keyterm"])


# ---- 2. Examples: a patient's condition is not redacted, and each example counts ----


def test_a_pregnant_patient_is_clinical_work_and_her_examples_line_is_kept():
    from app.guardrail import detect_redactions, scrub_plain

    assert detect_redactions(CALLS["dana"], allow_llm=False) == []
    assert scrub_plain("She was pregnant last spring.") == "[redacted]"
    assert scrub_plain("She went on maternity leave.") == "[redacted]"
    assert scrub_plain("She had surgery in May.") == "[redacted]"


def test_a_patients_dose_is_work_but_her_own_surgery_is_redacted_and_only_that_sentence():
    from app.guardrail import detect_redactions, scrub_plain, scrub_transcript

    assert scrub_plain("She caught a wrong dose for a kidney patient.") == "She caught a wrong dose for a kidney patient."
    assert scrub_plain("She was out for her own surgery.") == "[redacted]"
    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "Could you give me a concrete situation?"},
        {"t_seconds": 2, "speaker": "reference", "text": "She caught a wrong dose for a kidney patient. She was out for her own surgery in May."},
    ]
    hits = detect_redactions(transcript, allow_llm=False)
    assert [item["category"] for item in hits] == ["medical"]
    assert scrub_transcript(transcript, hits)[1]["text"] == "She caught a wrong dose for a kidney patient. [redacted]"


def test_the_models_redaction_removes_only_its_phrase_and_never_a_patients_condition(monkeypatch):
    from app.guardrail import detect_redactions, scrub_transcript

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "What should we know about how she handles medications?"},
        {"t_seconds": 2, "speaker": "reference", "text": "She caught a wrong dose for a kidney patient. She takes insulin herself, so she knows."},
    ]
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "redact_with_llm", lambda transcript: [
        {"category": "medical", "t_seconds": 2, "phrase": "a wrong dose for a kidney patient"},
        {"category": "medical", "t_seconds": 2, "phrase": "takes insulin herself"},
    ])
    hits = detect_redactions(transcript)
    assert hits == [{"category": "medical", "t_seconds": 2.0, "phrases": ["takes insulin herself"]}]
    assert scrub_transcript(transcript, hits)[1]["text"] == "She caught a wrong dose for a kidney patient. [redacted]"


@pytest.mark.parametrize("name", NAMES)
def test_both_extracted_examples_count_for_each_reference(name):
    from app.examples import count_examples

    quotes = [item.quote for item in _extract(name).concrete_examples]
    assert len(quotes) == 2
    assert count_examples(quotes, CALLS[name]) == 2


def test_two_examples_in_one_answer_are_two_examples():
    from app.examples import count_examples

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "Could you give me a concrete situation?"},
        {"t_seconds": 2, "speaker": "reference", "text": "She caught a wrong dose for a kidney patient. She learned to speak up in huddles and now leads handoffs."},
    ]
    quotes = ["She caught a wrong dose for a kidney patient.", "She learned to speak up in huddles and now leads handoffs.", "She caught a wrong dose"]
    assert count_examples(quotes, transcript) == 2


def test_an_example_in_a_redacted_line_still_counts_without_its_words():
    from app.examples import count_examples
    from app.guardrail import detect_redactions, scrub_transcript

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "Could you give me a concrete situation?"},
        {"t_seconds": 2, "speaker": "reference", "text": "While she was pregnant she still covered two night shifts for a sick coworker."},
        {"t_seconds": 4, "speaker": "reference", "text": "She caught a wrong dose for a kidney patient before it was given."},
    ]
    clean = scrub_transcript(transcript, detect_redactions(transcript, allow_llm=False))
    assert clean[1]["text"] == "[redacted]"
    quotes = ["she still covered two night shifts for a sick coworker", "She caught a wrong dose for a kidney patient"]
    assert count_examples(quotes, transcript) == 2


# ---- 3. Chris's name: "My name is Chris c h r I s h a l e e" ----


def test_chris_said_his_first_name_and_spelled_the_rest_in_one_breath():
    from app.voice.spelling import ASK_SAY_NAME, _replies, spoken_match, verify_identity

    heard = _replies(CALLS["chris"], ASK_SAY_NAME)
    assert heard == ["My name is Chris c h r I s h a l e e"]
    assert spoken_match(heard[0], "Chris Hale") == "match"
    identity = verify_identity(CALLS["chris"], reference_name="Chris Hale", organization="Mercy General")
    assert identity["reference_name"]["status"] == "confirmed"


@pytest.mark.parametrize("said, result", [
    ("It's Kris Hail.", "match"),
    ("Chris, H A L E.", "match"),
    ("Chris.", None),
    ("Jordan Price.", "differ"),
])
def test_a_partial_name_is_not_a_contradiction(said, result):
    from app.voice.spelling import spoken_match

    assert spoken_match(said, "Chris Hale") == result


# ---- Re-score from transcript ----


def test_rescore_reruns_scoring_report_and_ats_without_calling_and_the_models_yes_alone_earns_no_supervisor_credit(live, saturday, monkeypatch):  # noqa: F811
    """The re-score reruns everything from the stored transcripts without placing a call or sending a text.

    Supervisor credit used to fall back to the model's reading when the transcript was unclear, so the same check
    flipped between re-scores. Now only the transcript counts: these garbled answers say no supervision words and no
    yes to the supervision question, so the model's yes earns nothing and the breakdown says why."""
    check_id = live()
    with get_session() as session:
        placed = len(saturday)
        sms = len(session.exec(select(Message).where(Message.check_id == check_id)).all())
        ats = len(session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check_id)).all())
        attempts = len(session.exec(select(CallAttempt)).all())
    monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: _extract(_who(transcript)).model_copy(update={"supervisor_confirmed": True}))

    response = TestClient(app).post(f"/api/checks/{check_id}/rescore")

    assert response.status_code == 200, response.text
    assert response.json()["message"] == "Re-scored from the transcripts: high source, positive signal, CLEAR"
    with get_session() as session:
        check = session.get(Check, check_id)
        assert {_points(check, name, "supervisor") for name in NAMES.values()} == {"0/15"}
        for name in NAMES.values():
            supervisor = next(item for item in score_breakdown(_row(check, name)["source_reasons"]) if item["id"] == "supervisor")
            assert supervisor["note"] == "Not credited: supervision not confirmed in the transcript"
        assert len(saturday) == placed
        assert len(session.exec(select(Message).where(Message.check_id == check_id)).all()) == sms
        assert len(session.exec(select(CallAttempt)).all()) == attempts
        outbox = session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check_id).order_by(AtsOutbox.id)).all()
        assert len(outbox) == ats + 1 and outbox[-1].event == "completed"
        events = session.exec(select(Event).where(Event.check_id == check_id, Event.type == "rescored_by_operator")).all()
        assert len(events) == 1
        assert events[0].payload["after"] == {"source": "high", "signal": "positive", "result": "clear"}
        assert check.state == "completed"


def test_rescore_is_refused_while_calls_are_still_running(saturday, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
        check_id = start_check(session, "sunrise_staffing", "CAN-1001").check_id
    response = TestClient(app).post(f"/api/checks/{check_id}/rescore")
    assert response.status_code == 409
    assert response.json()["detail"] == "Not re-scored: the check is awaiting references"
    assert TestClient(app).post("/api/checks/CHK-NOPE/rescore").status_code == 404


def test_rescore_needs_the_model(live, monkeypatch):
    check_id = live()
    monkeypatch.setenv("OPENAI_API_KEY", "")
    response = TestClient(app).post(f"/api/checks/{check_id}/rescore")
    assert response.status_code == 409
    assert response.json()["detail"] == "Not re-scored: extraction needs OPENAI_API_KEY"


# ---- Re-score against the check as it is really stored ----

# The live calls' Vapi ids, and Dana's transcript exactly as call_attempts.transcript holds it: the guardrail of the day
# redacted her whole examples answer (a pregnant patient), so her examples cannot be found in what was stored.
VAPI_IDS = {"chris": "01a24cda-1ad8-7444-8d0b-f6a5030af341", "dana": "01a24cdd-fec1-7001-8b2c-64425723a07b"}
DANA_STORED = json.loads((FIXTURES / "chk_87a69062_dana_stored.json").read_text())


def _as_stored(session, check_id: str) -> dict[str, Reference]:
    refs = {ref.name: ref for ref in session.exec(select(Reference).where(Reference.check_id == check_id)).all()}
    for name, full in NAMES.items():
        attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == refs[full].ref_id, CallAttempt.status == "completed")).one()
        attempt.vapi_call_id = VAPI_IDS[name]
        if name == "dana":
            attempt.transcript = DANA_STORED
        session.add(attempt)
    session.commit()
    return refs


def _capture(folder: Path) -> None:
    for name, call_id in VAPI_IDS.items():
        (folder / f"2026120619{name}-end-of-call-report.json").write_text(json.dumps(_report(call_id, CALLS[name])))


@pytest.fixture
def extractions(monkeypatch):
    seen: list[list[dict]] = []

    def extract(transcript, ids):
        seen.append(transcript)
        return _extract(_who(transcript))

    return seen, extract


def test_the_stored_transcript_is_the_scrubbed_one_not_the_fixture():
    assert [line["text"] for line in DANA_STORED if line["t_seconds"] == 110.84] == ["[redacted]"]
    assert [line for line in DANA_STORED if line["t_seconds"] != 110.84] == [line for line in CALLS["dana"] if line["t_seconds"] != 110.84]


def test_rescore_reads_the_original_vapi_transcript_and_reruns_extraction(live, extractions, monkeypatch, tmp_path):
    seen, extract = extractions
    check_id = live()
    with get_session() as session:
        dana_id = _as_stored(session, check_id)["Dana Cole"].ref_id
    _capture(tmp_path)
    monkeypatch.setenv("VAPI_PAYLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(llm, "extract_interview_llm", extract)

    for _ in range(2):
        assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200

    assert len(seen) == 4, "every re-score runs extraction again for each reference"
    dana_read = next(t for t in seen if _who(t) == "dana")
    assert [line["text"] for line in dana_read if line["t_seconds"] == 110.84] == [line["text"] for line in CALLS["dana"] if line["t_seconds"] == 110.84]
    with get_session() as session:
        check = session.get(Check, check_id)
        assert _points(check, "Dana Cole", "examples") == "15/15"
        assert _row(check, "Chris Hale")["name_status"] == "confirmed"
        event = session.exec(select(Event).where(Event.check_id == check_id, Event.type == "rescored_by_operator").order_by(Event.id.desc())).first()
        assert set(event.payload["transcripts"].values()) == {"original Vapi transcript (captured end-of-call payload)"}
        stored = session.exec(select(CallAttempt).where(CallAttempt.ref_id == dana_id, CallAttempt.status == "completed")).one().transcript
        assert "[redacted]" not in [line["text"] for line in stored], "today's guardrail keeps a patient's condition"


def test_without_the_original_the_rescore_reads_the_stored_transcript_and_says_so(live, extractions, monkeypatch, tmp_path):
    seen, extract = extractions
    check_id = live()
    with get_session() as session:
        _as_stored(session, check_id)
    monkeypatch.setenv("VAPI_PAYLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(llm, "extract_interview_llm", extract)
    assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200
    with get_session() as session:
        check = session.get(Check, check_id)
        assert _points(check, "Dana Cole", "examples") == "0/15"
        event = session.exec(select(Event).where(Event.check_id == check_id, Event.type == "rescored_by_operator")).one()
        assert set(event.payload["transcripts"].values()) == {"stored transcript (scrubbed when the call ended)"}


def test_a_failed_rescore_keeps_nothing_half_done_but_leaves_a_trace(live, monkeypatch):
    check_id = live()
    with get_session() as session:
        assessments = len(session.exec(select(ReferenceAssessment)).all())

    def broken(transcript, ids):
        raise llm.LLMError("APITimeoutError: Request timed out.")

    monkeypatch.setattr(llm, "extract_interview_llm", broken)
    response = TestClient(app).post(f"/api/checks/{check_id}/rescore")
    assert response.status_code == 409
    assert response.json()["detail"] == "Not re-scored: extraction failed (APITimeoutError: Request timed out.)"
    with get_session() as session:
        assert len(session.exec(select(ReferenceAssessment)).all()) == assessments
        failed = session.exec(select(Event).where(Event.check_id == check_id, Event.type == "rescore_failed")).all()
        assert [event.payload["error"] for event in failed] == [response.json()["detail"]]


# ---- An empty extraction does not overwrite what the calls said ----


def _stored_answers(session, check_id: str) -> dict[str, dict]:
    refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
    return {
        ref.name: session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id, CallAttempt.status == "completed")).one().structured_answers
        for ref in refs
    }


def test_an_empty_extraction_is_retried_once_then_the_previous_answers_are_kept_with_a_note(live, monkeypatch):
    check_id = live()
    with get_session() as session:
        before = _stored_answers(session, check_id)
    assert all(any(stored["answers"].values()) for stored in before.values())
    calls: list[str] = []

    def empty(transcript, ids):
        calls.append(_who(transcript))
        return llm.InterviewExtract()

    monkeypatch.setattr(llm, "extract_interview_llm", empty)
    assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200

    assert sorted(calls) == ["chris", "chris", "dana", "dana"], "one retry per reference, no more"
    with get_session() as session:
        after = _stored_answers(session, check_id)
        check = session.get(Check, check_id)
        for name in NAMES.values():
            assert after[name]["answers"] == before[name]["answers"]
            assert after[name]["extraction_note"] == "extraction incomplete, kept previous answers"
            assert _row(check, name)["extraction_note"] == "extraction incomplete, kept previous answers"
        events = session.exec(select(Event).where(Event.check_id == check_id, Event.type == "extraction_incomplete")).all()
        assert sorted(event.payload["kept_previous"] for event in events) == [["answers"], ["answers"]]


def test_an_empty_extraction_that_the_retry_fills_is_used_without_a_note(live, monkeypatch):
    check_id = live()
    calls: list[str] = []

    def empty_then_full(transcript, ids):
        name = _who(transcript)
        calls.append(name)
        return llm.InterviewExtract() if calls.count(name) == 1 else _extract(name)

    monkeypatch.setattr(llm, "extract_interview_llm", empty_then_full)
    assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200

    assert sorted(calls) == ["chris", "chris", "dana", "dana"]
    with get_session() as session:
        after = _stored_answers(session, check_id)
        for name in NAMES:
            assert after[NAMES[name]]["answers"] == _extract(name).answer_map()
            assert after[NAMES[name]]["extraction_note"] is None


def test_findings_that_come_back_empty_keep_the_previous_ones_but_a_clean_call_is_not_retried(live, monkeypatch):
    check_id = live()
    finding = {"claim": "Covered two extra night shifts", "quote": "2 extra night shifts when we both should stop.", "t_seconds": 148.25, "sentiment": "positive"}
    with get_session() as session:
        refs = {ref.name: ref for ref in session.exec(select(Reference).where(Reference.check_id == check_id)).all()}
        attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == refs["Chris Hale"].ref_id, CallAttempt.status == "completed")).one()
        attempt.structured_answers = {**attempt.structured_answers, "findings": [finding]}
        session.add(attempt)
        session.commit()
    calls: list[str] = []

    def no_findings(transcript, ids):
        calls.append(_who(transcript))
        return _extract(_who(transcript))

    monkeypatch.setattr(llm, "extract_interview_llm", no_findings)
    assert TestClient(app).post(f"/api/checks/{check_id}/rescore").status_code == 200

    assert sorted(calls) == ["chris", "chris", "dana"], "Dana had no findings before, so none now is not a reason to ask again"
    with get_session() as session:
        after = _stored_answers(session, check_id)
        assert after["Chris Hale"]["findings"] == [finding]
        assert after["Chris Hale"]["extraction_note"] == "extraction incomplete, kept previous answers"
        assert after["Dana Cole"]["findings"] == [] and after["Dana Cole"]["extraction_note"] is None


@pytest.mark.parametrize("quote", [
    "In the past 2025, a patient went into rapid response.",
    "in the past twenty 25 a patient went into rapid response",
    "Um, Elena spotted it early, called the team, and stayed calm the whole time",
    "IN THE PAST 20 25 A PATIENT WENT INTO RAPID RESPONSE",
])
def test_quotes_match_through_case_punctuation_fillers_and_transcriber_spacing(quote):
    from app.report import locate_quote

    assert locate_quote(quote, CALLS["chris"]) is not None


def test_a_quote_nobody_said_is_still_dropped():
    from app.report import locate_quote

    assert locate_quote("She caught a wrong dose for a kidney patient before it was given", CALLS["chris"]) is None


def test_the_desk_offers_rescore_on_a_finished_check(live):
    check_id = live()
    client = TestClient(app)
    assert f'action="/checks/{check_id}/rescore"' in client.get(f"/checks/{check_id}").text
