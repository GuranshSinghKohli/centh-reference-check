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


# ---- 2. Silence ----


def _assistant(monkeypatch, **env):
    from app.voice.vapi import build_call_payload

    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-id")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.invalid")
    for key in ("VAPI_SILENCE_TIMEOUT_SECONDS", "VAPI_IDLE_TIMEOUT_SECONDS"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return build_call_payload(system_prompt="p", opening="o", metadata={})["assistant"]


def test_payload_asks_are_you_still_there_after_six_seconds_and_hangs_up_after_a_minute(monkeypatch):
    assistant = _assistant(monkeypatch)
    assert assistant["silenceTimeoutSeconds"] == 60
    plan = assistant["messagePlan"]
    assert plan["idleMessages"] == ["Are you still there?"]
    assert plan["idleTimeoutSeconds"] == 6
    assert plan["idleMessageResetCountOnUserSpeechEnabled"] is True


def test_silence_settings_come_from_env_and_stay_inside_vapi_limits(monkeypatch):
    assistant = _assistant(monkeypatch, VAPI_SILENCE_TIMEOUT_SECONDS="90", VAPI_IDLE_TIMEOUT_SECONDS="8")
    assert assistant["silenceTimeoutSeconds"] == 90
    assert assistant["messagePlan"]["idleTimeoutSeconds"] == 8
    assistant = _assistant(monkeypatch, VAPI_SILENCE_TIMEOUT_SECONDS="2", VAPI_IDLE_TIMEOUT_SECONDS="999")
    assert assistant["silenceTimeoutSeconds"] == 10
    assert assistant["messagePlan"]["idleTimeoutSeconds"] == 60
    assistant = _assistant(monkeypatch, VAPI_SILENCE_TIMEOUT_SECONDS="soon")
    assert assistant["silenceTimeoutSeconds"] == 60


def test_env_example_documents_the_silence_defaults():
    from pathlib import Path

    lines = (Path(__file__).resolve().parent.parent / ".env.example").read_text().splitlines()
    example = dict(line.split("=", 1) for line in lines if line and not line.startswith("#") and "=" in line)
    assert example["VAPI_SILENCE_TIMEOUT_SECONDS"] == "60"
    assert example["VAPI_IDLE_TIMEOUT_SECONDS"] == "6"


def test_prompt_moves_on_after_a_complete_answer_and_waits_only_mid_sentence():
    prompt = build_assistant_prompt(load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole")
    assert "never stay silent after a complete answer" in prompt
    assert "Only when an answer stops mid-sentence" in prompt
    assert "trails off" not in prompt


# ---- 3. Interrupted calls resume ----

# Attempt 11 of CHK-DAAF64AD: spelling done, dates answered, then silence after the role question.
CUT_OFF = [
    ("bot", OPENING),
    ("user", "Yep."),
    ("bot", "Thank you. Could you please spell your first and last name?"),
    ("user", "It's D a n a. C o l e."),
    ("bot", "So that's D A N A pause C O L E. Correct?"),
    ("user", "Yeah."),
    ("bot", "Thank you. Could you spell the name of the organization where you work together?"),
    ("user", "It's Mercy General, m e r c y. Space g e n e r a"),
    ("bot", "So that's m e r c y pause g e n e r a. Correct? When did you work together?"),
    ("user", "Yes."),
    ("bot", "A month and year for the start and the end is enough."),
    ("user", "It's June 20 24 to September 20 25."),
    ("bot", "What was their role while you worked together?"),
    ("user", "June 20 20"),
]


def _lines(messages):
    return [{"t_seconds": float(i * 3), "speaker": "agent" if role == "bot" else "reference", "text": text} for i, (role, text) in enumerate(messages)]


@pytest.mark.parametrize("reason", ["silence-timed-out", "customer-ended-call"])
def test_a_call_that_stops_after_the_reference_spoke_is_interrupted(reason):
    from app.voice.vapi import call_outcome

    assert call_outcome(reason, _lines(CUT_OFF)) == "interrupted"


def test_silence_before_anyone_answers_is_still_no_answer():
    from app.voice.vapi import call_outcome

    assert call_outcome("silence-timed-out", _lines([("bot", OPENING)])) == "no_answer"


def test_hanging_up_after_the_agent_says_goodbye_is_completed():
    from app.voice.vapi import call_outcome

    transcript = _lines([("bot", OPENING), ("user", "Yes, speaking."), ("bot", "Thank you for your time. Goodbye.")])
    assert call_outcome("customer-ended-call", transcript) == "completed"


def test_progress_lists_answered_questions_and_confirmed_spellings():
    from app.voice.progress import interview_progress

    progress = interview_progress(_lines(CUT_OFF), load_client("sunrise_staffing"), reference_name="Dana Cole", organization="Mercy General")
    assert progress["answered"] == ["recall_dates"]
    assert progress["spelled"] == ["reference_name", "organization"]
    assert progress["remaining"] == ["recall_role", "recall_supervisor", "reliability", "rehire", "working_style"]


def test_an_answer_counts_only_when_the_agent_moved_on():
    from app.voice.progress import interview_progress

    stalled = CUT_OFF[:-2] + [("bot", "What was their role while you worked together?"), ("user", "Just a moment."), ("bot", "Take your time.")]
    progress = interview_progress(_lines(stalled), load_client("sunrise_staffing"), reference_name="Dana Cole", organization="Mercy General")
    assert "recall_role" in progress["remaining"]


def test_answers_are_read_per_call_so_a_new_greeting_does_not_finish_a_cut_off_answer():
    from app.voice.progress import progress_across_calls

    calls = [_lines(CUT_OFF), _lines(CUT_OFF)]
    progress = progress_across_calls(calls, load_client("sunrise_staffing"), reference_name="Dana Cole", organization="Mercy General")
    assert progress["answered"] == ["recall_dates"]


def test_resumed_prompt_skips_spelling_and_answered_questions():
    from app.voice.prompt import Resume

    resume = Resume(skip_name=True, skip_organization=True, remaining=["recall_role", "rehire"])
    config = load_client("sunrise_staffing")
    prompt = build_assistant_prompt(config, candidate_name="Elena Park", reference_name="Dana Cole", resume=resume)
    assert "We were cut off earlier" in prompt
    assert "Could you please spell your first and last name?" not in prompt
    assert "Could you spell the name of the organization" not in prompt
    assert "When did you work together?" not in prompt
    assert "What was their role while you worked together?" in prompt
    assert "Would you work with them again" in prompt
    assert "How reliable were they" not in prompt
    assert "calling back" in first_message(config, "Dana Cole", "Elena Park", resumed=True)


def test_interrupted_call_keeps_the_transcript_retries_and_does_not_use_up_attempts(saturday, monkeypatch):  # noqa: F811
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        for call in range(1, 4):
            start_call(session, dana.ref_id, force=True)
            handle_vapi_event(session, _report(f"vapi-{call}", "silence-timed-out", CUT_OFF))
            ref = session.get(Reference, dana.ref_id)
            assert ref.status == "scheduled", f"call {call}"
            assert ref.call_attempts == 0
        attempt = session.get(CallAttempt, 1)
        assert attempt.status == "interrupted" and attempt.ended_reason == "interrupted"
        assert attempt.transcript[-1]["text"] == "June 20 20"
        assert _events(session, dana.check_id, "call_not_completed")[0]["outcome"] == "interrupted"
        assert _events(session, dana.check_id, "call_retry_scheduled")[0]["reason"] == "interrupted"


def test_an_endlessly_interrupted_reference_goes_to_a_person(saturday, monkeypatch):  # noqa: F811
    from app.workflow import MAX_INTERRUPTIONS

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        for call in range(1, MAX_INTERRUPTIONS + 2):
            start_call(session, dana.ref_id, force=True)
            handle_vapi_event(session, _report(f"vapi-{call}", "silence-timed-out", CUT_OFF))
        assert session.get(Reference, dana.ref_id).status == "interrupted"


def test_the_next_call_resumes_with_only_unanswered_questions(saturday, monkeypatch):  # noqa: F811
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "silence-timed-out", CUT_OFF))
        start_call(session, dana.ref_id, force=True)
    first, second = saturday[-2:]
    assert first["resume"] is None
    assert second["resume"].skip_name and second["resume"].skip_organization
    assert second["resume"].remaining == ["recall_role", "recall_supervisor", "reliability", "rehire", "working_style"]


def test_the_finished_interview_is_scored_on_both_calls(saturday, monkeypatch):  # noqa: F811
    from app import llm

    seen = []
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, allow_llm=True: [])
    monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: seen.append(transcript) or llm.InterviewExtract(relationship_confirmed=True))
    rest = [("bot", "We were cut off earlier. What was their role while you worked together?"), ("user", "She was a staff RN."), ("bot", "Thank you for your time. Goodbye.")]
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "silence-timed-out", CUT_OFF))
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-2", "assistant-ended-call", rest))
        texts = [line["text"] for line in seen[0]]
        assert texts[: len(CUT_OFF)] == [text for _, text in CUT_OFF]
        assert texts[-1] == "Thank you for your time. Goodbye."
        times = [line["t_seconds"] for line in seen[0]]
        assert times == sorted(times)
        assert session.get(Reference, dana.ref_id).status == "completed"


def test_both_dashboards_show_an_interrupted_call_and_the_next_retry(saturday, monkeypatch):  # noqa: F811
    from tests.test_live_run_fixes import _reference_card

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        check_id = dana.check_id
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        handle_vapi_event(session, _report("vapi-1", "silence-timed-out", CUT_OFF))
    card = _reference_card(TestClient(app).get(f"/checks/{check_id}").text, "Dana Cole")
    assert "Last call: interrupted, 5 questions left" in card
    assert "silence-timed-out" in card and "Next retry" in card
    body = TestClient(app).get(f"/api/checks/{check_id}").json()
    dana_json = {ref["name"]: ref for ref in body["references"]}["Dana Cole"]
    assert dana_json["last_call"]["outcome"] == "interrupted, 5 questions left"
    assert dana_json["transcript"][-1]["text"] == "June 20 20"


# ---- 4. Operator "Call again" ----


def _unreachable(session, monkeypatch, ref):
    monkeypatch.setenv("MESSAGING_MODE", "live")
    for call in (1, 2):
        start_call(session, ref.ref_id, force=True)
        handle_vapi_event(session, _report(f"vapi-{call}", "customer-did-not-answer"))
    assert session.get(Reference, ref.ref_id).status == "unreachable"


def test_call_again_rings_an_unreachable_reference_as_an_operator_override(saturday, monkeypatch):  # noqa: F811
    from app.workflow import call_again

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        _unreachable(session, monkeypatch, dana)
        assert session.get(Check, dana.check_id).state == "needs_review"
        attempt = call_again(session, dana.ref_id)
        assert attempt is not None and attempt.window_override == "operator"
        assert session.get(Reference, dana.ref_id).status == "calling"
        assert _events(session, dana.check_id, "operator_call_again")[-1] == {"ref_id": dana.ref_id, "previous_status": "unreachable"}
        handle_vapi_event(session, _report("vapi-3", "customer-did-not-answer"))
        assert session.get(Reference, dana.ref_id).status == "unreachable"
        assert len(_events(session, dana.check_id, "call_retry_scheduled")) == 1
    assert len(saturday) == 3


def test_call_again_works_for_an_interrupted_reference(saturday, monkeypatch):  # noqa: F811
    from app.workflow import MAX_INTERRUPTIONS, call_again

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        for call in range(1, MAX_INTERRUPTIONS + 2):
            start_call(session, dana.ref_id, force=True)
            handle_vapi_event(session, _report(f"vapi-{call}", "silence-timed-out", CUT_OFF))
        assert call_again(session, dana.ref_id) is not None
    assert saturday[-1]["resume"].remaining[0] == "recall_role"


def test_call_again_is_refused_for_other_statuses(saturday, monkeypatch):  # noqa: F811
    from app.workflow import call_again

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        with pytest.raises(ValueError, match="only unreachable or interrupted"):
            call_again(session, dana.ref_id)


def test_call_again_api_and_flags(saturday, monkeypatch):  # noqa: F811
    with get_session() as session:
        chris, dana = _references_scheduled(session)
        check_id, ref_id = dana.check_id, dana.ref_id
        _unreachable(session, monkeypatch, dana)
    client = TestClient(app)
    refs = {ref["name"]: ref for ref in client.get(f"/api/checks/{check_id}").json()["references"]}
    assert refs["Dana Cole"]["can_call_again"] is True
    assert refs["Chris Hale"]["can_call_again"] is False
    response = client.post(f"/api/references/{ref_id}/call-again")
    assert response.status_code == 200, response.text
    assert response.json()["message"].startswith("Calling Dana Cole again")
    assert client.post(f"/api/references/{refs['Chris Hale']['ref_id']}/call-again").status_code == 409


def test_desk_shows_call_again_for_an_unreachable_reference(saturday, monkeypatch):  # noqa: F811
    from tests.test_live_run_fixes import _reference_card

    with get_session() as session:
        chris, dana = _references_scheduled(session)
        check_id, ref_id = dana.check_id, dana.ref_id
        _unreachable(session, monkeypatch, dana)
    client = TestClient(app)
    card = _reference_card(client.get(f"/checks/{check_id}").text, "Dana Cole")
    assert f'action="/references/{ref_id}/call-again"' in card and "Call again" in card
    assert "call-again" not in _reference_card(client.get(f"/checks/{check_id}").text, "Chris Hale")
    response = client.post(f"/references/{ref_id}/call-again", follow_redirects=False)
    assert response.status_code == 303 and "Calling%20Dana%20Cole%20again" in response.headers["location"]


# ---- 6. Voicemail detection is off unless asked for ----


@pytest.mark.parametrize(
    "value, expected",
    [(None, "off"), ("", "off"), ("off", "off"), ("on", "vapi"), ("vapi", "vapi"), ("google", "google")],
)
def test_voicemail_detection_defaults_off_for_demo_stability(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("VAPI_VOICEMAIL_DETECTION", raising=False)
    else:
        monkeypatch.setenv("VAPI_VOICEMAIL_DETECTION", value)
    detection = _assistant(monkeypatch)["voicemailDetection"]
    assert (detection if isinstance(detection, str) else detection["provider"]) == expected


def test_env_example_ships_voicemail_detection_off():
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text()
    assert "\nVAPI_VOICEMAIL_DETECTION=off\n" in text


# ---- 7. Scheduling texts in the reference's own time ----

PACIFIC_AND_UNKNOWN = (
    "Dana Cole | former supervisor | yes | Registered Nurse | Mercy General | 2024-02 to 2025-11 | +1 213-555-7001 | dana.cole.1001@mercygeneral.org\n"
    "Chris Hale | colleague | no | Registered Nurse | Mercy General | 2024-06 to 2025-09 | +1 800-555-7101 | chris.hale.1001@mercygeneral.org"
)


def _refs_in_two_zones(session):
    from app.workflow import handle_candidate_message, import_workbook

    import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
    check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
    handle_candidate_message(session, check.check_id, PACIFIC_AND_UNKNOWN)
    return {ref.name: ref for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()}


def _last_text(session, ref):
    from app.models import Message

    return session.exec(select(Message).where(Message.party == ref.ref_id, Message.direction == "outbound").order_by(Message.id.desc())).first().body


def test_reference_time_zone_comes_from_their_area_code_else_the_candidate():
    with get_session() as session:
        refs = _refs_in_two_zones(session)
        assert refs["Dana Cole"].time_zone == "America/Los_Angeles"
        assert refs["Chris Hale"].time_zone == "America/New_York"


def test_now_inside_the_window_gets_calling_you_now_without_a_time():
    from app.workflow import handle_reference_message

    with get_session() as session:
        chris = _refs_in_two_zones(session)["Chris Hale"]
        handle_reference_message(session, chris.ref_id, "now")
        text = _last_text(session, chris)
        assert text.startswith("Great, Chris — calling you now.")
        assert "AM" not in text and "PM" not in text


def test_a_requested_time_is_shown_in_the_reference_zone_and_labelled():
    from app.workflow import handle_reference_message

    with get_session() as session:
        refs = _refs_in_two_zones(session)
        handle_reference_message(session, refs["Dana Cole"].ref_id, "tomorrow 2pm")
        handle_reference_message(session, refs["Chris Hale"].ref_id, "tomorrow 2pm")
        assert "We will call around Thu Dec 10, 2:00 PM PST (Pacific time, from your area code)." in _last_text(session, refs["Dana Cole"])
        assert "We will call around Thu Dec 10, 2:00 PM EST (Eastern time, the candidate's time zone)." in _last_text(session, refs["Chris Hale"])


def test_now_outside_the_reference_window_names_the_next_local_time():
    from app.workflow import handle_reference_message

    with get_session() as session:
        dana = _refs_in_two_zones(session)["Dana Cole"]
        handle_reference_message(session, dana.ref_id, "now")
        text = _last_text(session, dana)
        assert "calling you now" not in text
        assert "Wed Dec 9, 9:00 AM PST (Pacific time, from your area code)" in text
        assert "the earliest time in our calling hours" in text


def test_a_candidate_time_zone_reply_does_not_overwrite_a_reference_area_code_zone():
    from app.workflow import _save_time_zone

    with get_session() as session:
        refs = _refs_in_two_zones(session)
        check = session.get(Check, refs["Dana Cole"].check_id)
        from app.models import Candidate

        _save_time_zone(session, check, session.get(Candidate, "CAN-1001"), "America/Chicago")
        assert session.get(Reference, refs["Dana Cole"].ref_id).time_zone == "America/Los_Angeles"
        assert session.get(Reference, refs["Chris Hale"].ref_id).time_zone == "America/Chicago"
