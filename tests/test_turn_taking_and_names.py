"""Turn-taking settings and deterministic name spelling for live calls."""

import pytest

from app.client_config import load_client
from app.voice.prompt import build_assistant_prompt

SUNRISE = load_client("sunrise_staffing")


def _payload(monkeypatch, **env):
    from app.voice.vapi import build_call_payload

    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-id")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.invalid")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return build_call_payload(system_prompt="p", opening="o", metadata={})["assistant"]


def _prompt():
    return build_assistant_prompt(SUNRISE, candidate_name="Elena Park", reference_name="Dana Cole")


# ---- 1. Turn-taking ----


def test_payload_waits_before_speaking_with_defaults(monkeypatch):
    for key in ("VAPI_WAIT_SECONDS", "VAPI_NO_PUNCTUATION_WAIT_SECONDS", "VAPI_SMART_ENDPOINTING", "VAPI_LIVEKIT_WAIT_FUNCTION"):
        monkeypatch.delenv(key, raising=False)
    plan = _payload(monkeypatch)["startSpeakingPlan"]
    assert plan["waitSeconds"] == 0.8
    assert plan["transcriptionEndpointingPlan"]["onNoPunctuationSeconds"] == 1.8
    assert plan["smartEndpointingPlan"] == {"provider": "livekit", "waitFunction": "200 + 4000 * x"}
    rule = plan["customEndpointingRules"][0]
    assert rule["type"] == "customer" and rule["timeoutSeconds"] == 1.8


def test_env_example_documents_the_code_defaults():
    from pathlib import Path

    lines = (Path(__file__).resolve().parent.parent / ".env.example").read_text().splitlines()
    example = dict(line.split("=", 1) for line in lines if line and not line.startswith("#") and "=" in line)
    assert example["VAPI_WAIT_SECONDS"] == "0.8"
    assert example["VAPI_NO_PUNCTUATION_WAIT_SECONDS"] == "1.8"
    assert example["VAPI_LIVEKIT_WAIT_FUNCTION"] == "200 + 4000 * x"


def test_payload_turn_taking_comes_from_env(monkeypatch):
    plan = _payload(monkeypatch, VAPI_WAIT_SECONDS="2.5", VAPI_NO_PUNCTUATION_WAIT_SECONDS="4", VAPI_SMART_ENDPOINTING="off")["startSpeakingPlan"]
    assert plan["waitSeconds"] == 2.5
    assert plan["transcriptionEndpointingPlan"]["onNoPunctuationSeconds"] == 4.0
    assert plan["customEndpointingRules"][0]["timeoutSeconds"] == 4.0
    assert "smartEndpointingPlan" not in plan


def test_bad_turn_taking_values_fall_back_to_defaults(monkeypatch):
    plan = _payload(monkeypatch, VAPI_WAIT_SECONDS="soon", VAPI_NO_PUNCTUATION_WAIT_SECONDS="-1")["startSpeakingPlan"]
    assert plan["waitSeconds"] == 0.8
    assert plan["transcriptionEndpointingPlan"]["onNoPunctuationSeconds"] == 1.8


def test_unpunctuated_speech_rule_matches_only_unfinished_answers():
    import re

    from app.voice.vapi import UNFINISHED_SPEECH

    pattern = re.compile(UNFINISHED_SPEECH)
    assert pattern.search("she worked with me on")
    assert pattern.search("um, I think it was ")
    assert not pattern.search("She was reliable.")
    assert not pattern.search("Was she reliable?")
    assert not pattern.search("from 2024 to 2025")


def test_assistant_stops_speaking_when_the_reference_talks(monkeypatch):
    stop = _payload(monkeypatch)["stopSpeakingPlan"]
    assert stop["numWords"] == 0
    assert stop["voiceSeconds"] <= 0.3
    assert stop["backoffSeconds"] >= 1


# ---- 2. Fixed call order with spelling steps ----

SPELL_NAME = "Could you please spell your first and last name?"
SPELL_ORG = "Could you spell the name of the organization where you worked together?"


@pytest.mark.parametrize("client_id", ["sunrise_staffing", "metro_health_vms"])
def test_prompt_runs_consent_then_spelling_then_recall_then_client_questions(client_id):
    config = load_client(client_id)
    prompt = build_assistant_prompt(config, candidate_name="Elena Park", reference_name="Dana Cole")
    consent = prompt.index("Step 1")
    name = prompt.index(SPELL_NAME)
    org = prompt.index(SPELL_ORG)
    recall = prompt.index("When did you work together")
    client = prompt.index(config.questions[0].text)
    assert consent < name < org < recall < client
    assert prompt.index("Step 2") < name < prompt.index("Step 3") < org < prompt.index("Step 4") < recall < prompt.index("Step 5") < client


def test_spelling_steps_read_back_letter_by_letter_and_never_spell_first():
    prompt = _prompt()
    step2 = prompt[prompt.index("Step 2") : prompt.index("Step 4")]
    assert "one letter at a time" in step2
    assert "correct?" in step2
    assert "exactly the letters they said" in step2
    assert "D-A-N-A" not in prompt


def test_candidate_name_is_never_spelled_only_said_and_confirmed():
    prompt = _prompt()
    assert "Never ask the reference to spell the candidate's name" in prompt
    assert "Say that name exactly as written" in prompt
    assert "E-L-E-N-A" not in prompt
    assert "Mercy" not in prompt


# ---- 2. Names come from spelled letters or records, never from speech-to-text guesses ----


@pytest.mark.parametrize(
    "spoken, record, expected",
    [
        ("D A N A, C O L E.", "Dana Cole", "Dana Cole"),
        ("D-A-N-A C-O-L-E", None, "Dana Cole"),
        ("Sure. Dana, D as in David, A, N, A. Cole, C O L E.", "Dana Cole", "Dana Cole"),
        ("d. a. n. a. space k. o. h. l.", None, "Dana Kohl"),
        ("M C double L O Y", None, "Mclloy"),
        ("M A R Y hyphen J A N E space O apostrophe B R I E N", None, "Mary-Jane O'Brien"),
        ("D A N A K O H L", "Dana Cole", "Dana Kohl"),
        ("M E R C Y G E N E R A L", "Mercy General", "Mercy General"),
        ("S T space L U K E apostrophe S", None, "St Luke's"),
        ("I'd rather not, sorry.", "Dana Cole", None),
    ],
)
def test_letters_become_a_name_without_any_model(spoken, record, expected):
    from app.voice.spelling import letters_to_name

    assert letters_to_name(spoken, record) == expected


def _line(t, speaker, text):
    return {"t_seconds": float(t), "speaker": speaker, "text": text}


def _call(name_turns, org_turns, extra=()):
    lines = [
        _line(0, "agent", "Hi Dana Cole, this is an AI assistant from Senth. Is now still a good time?"),
        _line(3, "reference", "Yes, go ahead."),
        _line(5, "agent", SPELL_NAME),
        *name_turns,
        _line(30, "agent", SPELL_ORG),
        *org_turns,
        _line(60, "agent", "When did you work together?"),
        _line(63, "reference", "Donna Coal here, I worked with Elaina at Mercy Journal from 2024."),
        *extra,
    ]
    return lines


def test_spelled_and_confirmed_names_match_records():
    from app.voice.spelling import verify_identity

    transcript = _call(
        [_line(8, "reference", "D A N A"), _line(10, "reference", "C O L E"), _line(14, "agent", "So that's D-A-N-A, C-O-L-E, correct?"), _line(17, "reference", "Yes, correct.")],
        [_line(33, "reference", "M E R C Y, G E N E R A L."), _line(40, "agent", "So that's M-E-R-C-Y, G-E-N-E-R-A-L, correct?"), _line(43, "reference", "That's right.")],
    )
    identity = verify_identity(transcript, reference_name="Dana Cole", organization="Mercy General")
    assert identity["reference_name"] == {"value": "Dana Cole", "spelled": "D-A-N-A C-O-L-E", "source": "spelled_matches_records", "status": "confirmed"}
    assert identity["organization"]["value"] == "Mercy General"
    assert identity["organization"]["status"] == "confirmed"


def test_a_correction_after_the_read_back_wins():
    from app.voice.spelling import verify_identity

    transcript = _call(
        [_line(8, "reference", "D A N A C O L L"), _line(14, "agent", "So that's D-A-N-A, C-O-L-L, correct?"), _line(17, "reference", "No, the last name is C O L E."),
         _line(20, "agent", "So that's C-O-L-E, correct?"), _line(22, "reference", "Yes.")],
        [],
    )
    identity = verify_identity(transcript, reference_name="Dana Cole", organization="Mercy General")
    assert identity["reference_name"]["value"] == "Dana Cole"
    assert identity["reference_name"]["status"] == "confirmed"


@pytest.mark.parametrize(
    "record, letters, expected, status",
    [("Dana Cole", "D A N A C O L E", "Dana Cole", "confirmed"), ("Dana Cole", "D A N A K O H L", "Dana Kohl", "mismatch")],
)
def test_yes_followed_by_the_full_spelling_again_confirms_it(record, letters, expected, status):
    from app.voice.spelling import verify_identity

    transcript = [_line(0, "agent", SPELL_NAME), _line(3, "reference", letters), _line(6, "agent", "So that's it, correct?"), _line(9, "reference", f"Yes, that's {letters}.")]
    item = verify_identity(transcript, reference_name=record, organization=None)["reference_name"]
    assert (item["value"], item["status"]) == (expected, status)


def test_a_confirmed_spelling_that_differs_from_records_is_kept_as_a_mismatch():
    from app.voice.spelling import verify_identity

    confirmed = _call([_line(8, "reference", "D A N A, K O H L"), _line(14, "agent", "So that's D-A-N-A, K-O-H-L, correct?"), _line(17, "reference", "Yep.")], [])
    silent = _call([_line(8, "reference", "D A N A, K O H L")], [])
    assert verify_identity(confirmed, reference_name="Dana Cole", organization=None)["reference_name"] == {
        "value": "Dana Kohl", "spelled": "D-A-N-A K-O-H-L", "source": "spelled", "status": "mismatch"}
    assert verify_identity(silent, reference_name="Dana Cole", organization=None)["reference_name"]["status"] == "unconfirmed"


def test_names_not_spelled_are_unconfirmed_and_never_taken_from_speech():
    from app.voice.spelling import verify_identity

    transcript = _call([_line(8, "reference", "I'd rather not.")], [_line(33, "reference", "Mercy Journal, you know it.")])
    identity = verify_identity(transcript, reference_name="Dana Cole", organization="Mercy General")
    assert identity["reference_name"] == {"value": "Dana Cole", "spelled": None, "source": "records", "status": "unconfirmed"}
    assert identity["organization"] == {"value": "Mercy General", "spelled": None, "source": "records", "status": "unconfirmed"}
    assert "Donna" not in str(identity) and "Journal" not in str(identity)


def test_no_records_and_no_spelling_leaves_the_name_empty():
    from app.voice.spelling import verify_identity

    identity = verify_identity(_call([], []), reference_name="Dana Cole", organization=None)
    assert identity["organization"] == {"value": None, "spelled": None, "source": None, "status": "unconfirmed"}


# ---- Identity is stored with every call ----

from sqlmodel import select  # noqa: E402

from app.db import get_session  # noqa: E402
from app.models import CallAttempt, Check, Reference  # noqa: E402
from app.samples import sample_reply  # noqa: E402
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook, record_simulated_outcome  # noqa: E402


def _refs(session):
    import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
    check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
    handle_candidate_message(session, check.check_id, sample_reply(SUNRISE, "CAN-1001"))
    refs = session.exec(select(Reference).where(Reference.check_id == check.check_id).order_by(Reference.name)).all()
    for ref in refs:
        handle_reference_message(session, ref.ref_id, "I'm free now")
    return refs


def _identity(session, ref_id):
    attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id)).one()
    return attempt.structured_answers["identity"]


def test_simulated_call_with_spelling_stores_confirmed_identity():
    with get_session() as session:
        chris, dana = _refs(session)
        record_simulated_outcome(session, dana.ref_id, "strong")
        identity = _identity(session, dana.ref_id)
        assert identity["reference_name"]["value"] == "Dana Cole"
        assert identity["reference_name"]["status"] == "confirmed"
        assert identity["organization"]["value"] == "Mercy General"
        assert identity["organization"]["status"] == "confirmed"


def test_reference_who_declines_to_spell_is_stored_unconfirmed():
    with get_session() as session:
        chris, dana = _refs(session)
        record_simulated_outcome(session, dana.ref_id, "generic")
        identity = _identity(session, dana.ref_id)
        assert identity["reference_name"] == {"value": "Dana Cole", "spelled": None, "source": "records", "status": "unconfirmed"}


def test_live_call_ignores_the_transcribers_guess_and_the_models_names(monkeypatch):
    from app import llm
    from app.workflow import handle_vapi_event, start_call

    monkeypatch.setattr("app.workflow.place_call", lambda **kwargs: "vapi-1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "extract_interview_llm", lambda transcript, ids: llm.InterviewExtract(
        relationship_confirmed=True,
        name_spellings=[llm.NameSpelling(name="Donna Coal", kind="person", spelled="D-O-N-N-A", confirmed=True)],
    ))
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, allow_llm=True: [])
    with get_session() as session:
        chris, dana = _refs(session)
        monkeypatch.setenv("MESSAGING_MODE", "live")
        start_call(session, dana.ref_id, force=True)
        messages = [
            {"role": "bot", "message": "Hi Dana Cole. Is now a good time?", "secondsFromStart": 0},
            {"role": "user", "message": "Yes.", "secondsFromStart": 2},
            {"role": "bot", "message": SPELL_NAME, "secondsFromStart": 4},
            {"role": "user", "message": "Donna Coal. I'd rather not spell it.", "secondsFromStart": 6},
            {"role": "bot", "message": "When did you work together?", "secondsFromStart": 9},
            {"role": "user", "message": "From 2024 at Mercy Journal.", "secondsFromStart": 11},
        ]
        handle_vapi_event(session, {"message": {"type": "end-of-call-report", "endedReason": "assistant-ended-call", "call": {"id": "vapi-1"}, "artifact": {"messages": messages}}})
        identity = _identity(session, dana.ref_id)
        assert identity["reference_name"]["value"] == "Dana Cole"
        # "Donna Coal" sounds like the listing, so it confirms the listed spelling without showing the guess.
        assert identity["reference_name"]["status"] == "confirmed"
        assert identity["reference_name"]["source"] == "spoken_matches_records"
        assert identity["organization"]["value"] == "Mercy General"
        assert "Donna" not in str(identity) and "Journal" not in str(identity)


# ---- Report uses only spelled or recorded names ----

import json  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

GUESSES = ["Elaina", "Donna", "Coal", "Journal"]


def _complete(session, scenarios=("strong", "strong"), inject=False, monkeypatch=None):
    if inject:
        from app.llm import FindingDraft
        from app.voice import simulate

        original = simulate.build

        def with_guesses(scenario, candidate, ref):
            extract, transcript = original(scenario, candidate, ref)
            line = "Elaina was dependable, Donna Coal at Mercy Journal told me so."
            transcript = transcript + [{"t_seconds": 500.0, "speaker": "reference", "text": line}]
            extract.findings = list(extract.findings) + [FindingDraft(claim="Donna Coal said Elaina was dependable.", quote=line, t_seconds=500.0, sentiment="positive")]
            return extract, transcript

        monkeypatch.setattr("app.workflow.build_simulation", with_guesses)
    chris, dana = _refs(session)
    for ref, scenario in zip((chris, dana), scenarios):
        record_simulated_outcome(session, ref.ref_id, scenario)
    check = session.get(Check, chris.check_id)
    assert check.state == "completed", check.state
    return check


def test_report_rows_carry_name_and_organization_status():
    with get_session() as session:
        check = _complete(session, ("strong", "generic"))
        rows = {row["name"]: row for row in check.report["references"]}
        assert rows["Chris Hale"]["name_status"] == "confirmed"
        assert rows["Dana Cole"]["name_status"] == "unconfirmed"
        assert rows["Dana Cole"]["organization"] == "Mercy General"
        assert rows["Dana Cole"]["organization_status"] == "unconfirmed"
        check_id = check.check_id
    from app.main import app

    html = TestClient(app).get(f"/checks/{check_id}").text
    assert "name unconfirmed" in html


def test_report_never_contains_a_name_from_speech_to_text(monkeypatch):
    with get_session() as session:
        check = _complete(session, inject=True, monkeypatch=monkeypatch)
        text = json.dumps(check.report)
        for guess in GUESSES:
            assert guess not in text
        assert "[name] was dependable" in text
        assert "Elena Park" in check.report["narrative"]


def test_model_narrative_with_a_stray_name_is_replaced(monkeypatch):
    from app import llm

    seen = {}

    def narrative(packet):
        seen["packet"] = packet
        return "Elaina Park is recommended, according to Donna."

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, allow_llm=True: [])
    monkeypatch.setattr(llm, "draft_narrative_llm", narrative)
    with get_session() as session:
        check = _complete(session)
        assert "Elena Park" in seen["packet"]
        assert "Elaina" not in check.report["narrative"] and "Donna" not in check.report["narrative"]
        assert check.report["narrative"].startswith("Elena Park (CAN-1001)")


def test_model_narrative_that_uses_the_records_name_is_kept(monkeypatch):
    from app import llm

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, allow_llm=True: [])
    kept = "Elena Park is recommended. Dana Cole at Mercy General said she took an extra admission and still finished handoff on time."
    monkeypatch.setattr(llm, "draft_narrative_llm", lambda packet: kept)
    with get_session() as session:
        check = _complete(session)
        assert check.report["narrative"] == kept


def test_name_guard_flags_only_names_outside_spelling_and_records():
    from app.names import foreign_names, mask_names

    allowed = {"Elena Park", "Dana Cole", "Mercy General", "Sunrise Staffing"}
    assert foreign_names("Elena Park was steady on 4 West in the ICU in March. I'd rehire her.", allowed) == []
    assert foreign_names("She trained with Elaina and Donna at Mercy Journal.", allowed) == ["Elaina", "Donna", "Journal"]
    near = ["Elena", "Park", "Dana", "Cole"]
    assert mask_names("Elaina was great, Donna said so.", allowed, near) == "[name] was great, [name] said so."
    assert mask_names("She was great on 4 West.", allowed, near) == "She was great on 4 West."
    for sentence in ["Recalled dates do not overlap.", "Did not give a specific example.", "Recalled role does not match.",
                     "Could not give a specific example.", "Would rehire. Called out once.", "Clear about the dates."]:
        assert mask_names(sentence, {"Marcus Reed", "Riley Chen", "Dana Cole"}, ["Marcus", "Reed", "Riley", "Chen", "Dana", "Cole"]) == sentence


def test_prompt_tells_the_agent_to_wait_for_unfinished_answers():
    prompt = _prompt()
    assert "Take your time" in prompt
    assert "never move to the next question until the current one is answered" in prompt.lower()
