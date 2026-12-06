"""Live check CHK-DF033AE4: both references were real, yet Chris was flagged as an identity mismatch,
neither got credit for concrete examples, and Chris's dates were read as not recalled."""

import json
from pathlib import Path

import pytest

from app.voice.spelling import close_letters, spoken_match, verify_identity

FIXTURES = Path(__file__).parent / "fixtures"
DANA_CALL = json.loads((FIXTURES / "chk_df033ae4_dana_call.json").read_text())
CHRIS_CALL = json.loads((FIXTURES / "chk_df033ae4_chris_call.json").read_text())


# ---- 1. Identity: say first, spell only when it does not match, compare with a letter-confusion table ----


@pytest.mark.parametrize("transcript, name", [(DANA_CALL, "Dana Cole"), (CHRIS_CALL, "Chris Hale")])
def test_both_live_references_are_confirmed(transcript, name):
    identity = verify_identity(transcript, reference_name=name, organization="Mercy General")
    assert identity["reference_name"]["status"] == "confirmed", identity
    assert identity["organization"]["status"] == "confirmed", identity
    assert identity["reference_name"]["value"] == name
    assert identity["organization"]["value"] == "Mercy General"


def test_dana_is_confirmed_by_the_name_she_said():
    identity = verify_identity(DANA_CALL, reference_name="Dana Cole", organization="Mercy General")
    assert identity["reference_name"]["source"] == "spoken_matches_records"
    assert identity["organization"]["source"] == "spoken_matches_records"


def test_chris_is_confirmed_by_his_spelling_through_the_confusion_table():
    identity = verify_identity(CHRIS_CALL, reference_name="Chris Hale", organization="Mercy General")
    assert identity["reference_name"]["source"] == "spelled_close_to_records"
    assert identity["organization"]["source"] == "spelled_close_to_records"


@pytest.mark.parametrize(
    "spelled, record, close",
    [
        ("B-H-R-I-S H-A-L-E", "Chris Hale", True),  # B/C
        ("C-H-R-I-F H-A-L-E", "Chris Hale", True),  # F/S
        ("N-E-R-C-Y G-E-N-E-R-A-L", "Mercy General", True),  # M/N
        ("D-A-N-A C-O-L-E", "Dana Cole", True),
        ("J-O-R-D-A-N P-R-I-C-E", "Chris Hale", False),
        ("D-A-N-A E-O-N-E", "Chris Hale", False),
        ("S-A-I-N-T L-U-K-E-S", "Mercy General", False),
    ],
)
def test_letter_confusion_table(spelled, record, close):
    assert close_letters(spelled, record) is close


@pytest.mark.parametrize(
    "said, record, result",
    [
        ("Yes. This is Dana Cole speaking.", "Dana Cole", "match"),
        ("It's Kris Hail.", "Chris Hale", "match"),
        ("Dana Kolts.", "Dana Cole", "match"),
        ("It's Mercy General.", "Mercy General", "match"),
        ("Jordan Price.", "Chris Hale", "differ"),
        ("Speaking.", "Chris Hale", None),
    ],
)
def test_spoken_names_match_phonetically(said, record, result):
    assert spoken_match(said, record) == result


def test_the_spelling_parser_reads_c_for_cat_once_and_corrects_the_word_read_back():
    from app.voice.spelling import _answer, ASK_REFERENCE_NAME

    name, confirmed, candidates = _answer(CHRIS_CALL, ASK_REFERENCE_NAME, "Chris Hale")
    assert name == "Chrif Hale"
    assert "Chris Hale" in candidates  # the read-back he agreed to


def test_a_different_person_who_says_and_spells_another_name_is_still_a_mismatch():
    transcript = [
        {"t_seconds": 0.0, "speaker": "agent", "text": "Could you please tell me your full name?"},
        {"t_seconds": 2.0, "speaker": "reference", "text": "Jordan Price."},
        {"t_seconds": 4.0, "speaker": "agent", "text": "Could you please spell your first and last name?"},
        {"t_seconds": 6.0, "speaker": "reference", "text": "J O R D A N, P R I C E."},
        {"t_seconds": 8.0, "speaker": "agent", "text": "So that's J-O-R-D-A-N P-R-I-C-E, correct?"},
        {"t_seconds": 10.0, "speaker": "reference", "text": "Yes."},
    ]
    item = verify_identity(transcript, reference_name="Chris Hale", organization=None)["reference_name"]
    assert item["status"] == "mismatch" and item["value"] == "Jordan Price"


def test_a_name_that_matches_when_said_needs_no_spelling():
    transcript = [
        {"t_seconds": 0.0, "speaker": "agent", "text": "Could you please tell me your full name?"},
        {"t_seconds": 2.0, "speaker": "reference", "text": "Chris Hale."},
        {"t_seconds": 4.0, "speaker": "agent", "text": "Thank you. What is the name of the organization where you worked together?"},
        {"t_seconds": 6.0, "speaker": "reference", "text": "Mercy General."},
    ]
    identity = verify_identity(transcript, reference_name="Chris Hale", organization="Mercy General")
    assert [item["status"] for item in identity.values()] == ["confirmed", "confirmed"]
    assert [item["source"] for item in identity.values()] == ["spoken_matches_records", "spoken_matches_records"]


def test_prompt_asks_to_say_the_name_first_and_spells_only_when_it_sounds_different():
    from app.client_config import load_client
    from app.voice.prompt import SAY_ORGANIZATION, SAY_REFERENCE_NAME, SPELL_ORGANIZATION, SPELL_REFERENCE_NAME, build_assistant_prompt

    prompt = build_assistant_prompt(load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole")
    assert prompt.index(SAY_REFERENCE_NAME) < prompt.index(SPELL_REFERENCE_NAME) < prompt.index(SAY_ORGANIZATION) < prompt.index(SPELL_ORGANIZATION)
    assert "sounds like Dana Cole" in prompt and "without asking them to spell it" in prompt
    assert "Mercy" not in prompt


def test_a_simulated_call_confirms_by_saying_and_skips_spelling():
    from app.personas import Persona, simulated_call
    from app.voice.prompt import SPELL_ORGANIZATION, SPELL_REFERENCE_NAME
    from app.models import Candidate, Reference

    candidate = Candidate(candidate_id="CAN-1", client_id="sunrise_staffing", first_name="Elena", last_name="Park")
    ref = Reference(ref_id="REF-1", check_id="CHK-1", name="Dana Cole", organization="Mercy General", phone="+12025550191")
    _, transcript = simulated_call(Persona("Dana Cole"), candidate, ref)
    texts = [line["text"] for line in transcript]
    assert SPELL_REFERENCE_NAME not in texts and SPELL_ORGANIZATION not in texts
    identity = verify_identity(transcript, reference_name="Dana Cole", organization="Mercy General")
    assert {item["source"] for item in identity.values()} == {"spoken_matches_records"}


def test_a_spoken_match_is_settled_so_a_resumed_call_does_not_ask_again():
    from app.client_config import load_client
    from app.voice.progress import interview_progress

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "Could you please tell me your full name?"},
        {"t_seconds": 2, "speaker": "reference", "text": "Chris Hale."},
        {"t_seconds": 4, "speaker": "agent", "text": "Thank you. What is the name of the organization where you worked together?"},
        {"t_seconds": 6, "speaker": "reference", "text": "Mercy General."},
    ]
    progress = interview_progress(transcript, load_client("sunrise_staffing"), reference_name="Chris Hale", organization="Mercy General")
    assert progress["identified"] == ["reference_name", "organization"]


# ---- 2. Concrete examples: the events they told are counted even when the model's quote is tidied or missing ----


def _extract(name):
    from app.llm import InterviewExtract

    return InterviewExtract.model_validate(json.loads((FIXTURES / f"chk_df033ae4_{name}_extract.json").read_text()))


@pytest.mark.parametrize("transcript, events", [
    (DANA_CALL, ["covered an open shift for 2 nights", "wrong dose for a patient with kidney problems"]),
    (CHRIS_CALL, ["picked up 2 extra night shift", "blood pressure dropped suddenly"]),
])
def test_the_events_each_reference_told_are_found_in_the_transcript(transcript, events):
    from app.examples import detect_examples

    found = " | ".join(item["quote"] for item in detect_examples(transcript))
    assert len(detect_examples(transcript)) >= 2, found
    for event in events:
        assert event in found


@pytest.mark.parametrize("transcript, name", [(DANA_CALL, "dana"), (CHRIS_CALL, "chris")])
def test_the_live_extract_now_earns_the_examples_points(transcript, name):
    from app.examples import count_examples
    from app.scoring import score_source

    extract = _extract(name)
    count = count_examples([item.quote for item in extract.concrete_examples], transcript)
    assert count >= 2
    source = score_source(
        relationship_confirmed=True, claimed_from="2024-02", claimed_to="2025-11", recalled_from=None, recalled_to=None,
        claimed_title=None, recalled_title=None, supervisor_confirmed=True, email_domain_matches_org=True,
        concrete_examples=count, equals_candidate_contact=False, reference_ring=False,
    )
    assert "+15 at least two concrete examples" in source.reasons


def test_a_tidied_quote_and_one_split_over_two_lines_still_verify():
    from app.report import keep_findings, locate_quote

    tidied = "She caught a medication order that had the wrong dose for a patient with kidney problems."
    assert "She wants got a medication" in locate_quote(tidied, DANA_CALL)
    split = "A post op patient's blood pressure dropped suddenly. She took the message early and called a rapid response."
    located = locate_quote(split, CHRIS_CALL)
    assert located and "dropped suddenly" in located and "called a rapid response" in located
    kept = keep_findings([{"claim": "Caught a dosing error", "quote": tidied, "t_seconds": 184.0, "sentiment": "positive"}], DANA_CALL)
    assert kept[0]["quote"].startswith("And she she is very thorough.")


def test_general_praise_and_recall_answers_are_not_examples():
    from app.examples import detect_examples
    from app.report import locate_quote

    transcript = [
        {"t_seconds": 0, "speaker": "agent", "text": "When did you work together? A month and year for the start and the end is enough."},
        {"t_seconds": 2, "speaker": "reference", "text": "We worked together from June 2024 to September 2025 on nights."},
        {"t_seconds": 4, "speaker": "agent", "text": "How reliable were they with attendance?"},
        {"t_seconds": 6, "speaker": "reference", "text": "She was always reliable and a great colleague to have around."},
    ]
    assert detect_examples(transcript) == []
    assert locate_quote("She saved a patient during a code.", transcript) is None


# ---- 3. Dates: a spoken year the transcriber split is still a year ----


@pytest.mark.parametrize("said, parsed", [
    ("June 20, 24", (2024, 6)),
    ("September 20 25", (2025, 9)),
    ("20 24", (2024, 1)),
    ("June 20, 2024", (2024, 6)),
    ("2024-06", (2024, 6)),
])
def test_split_spoken_years_parse(said, parsed):
    from app.normalize import parse_year_month

    assert parse_year_month(said) == parsed


def test_chris_live_dates_earn_the_full_twenty_points():
    from app.scoring import score_source

    extract = _extract("chris")
    assert (extract.recalled_from, extract.recalled_to) == ("June 20, 24", "September 20, 25")
    source = score_source(
        relationship_confirmed=True, claimed_from="2024-06", claimed_to="2025-09",
        recalled_from=extract.recalled_from, recalled_to=extract.recalled_to,
        claimed_title=None, recalled_title=None, supervisor_confirmed=True, email_domain_matches_org=True,
        concrete_examples=2, equals_candidate_contact=False, reference_ring=False,
    )
    assert source.dates_overlap is True
    assert "+20 recalled dates overlap the candidate's claim" in source.reasons
    assert not any("could not recall" in reason for reason in source.reasons)
