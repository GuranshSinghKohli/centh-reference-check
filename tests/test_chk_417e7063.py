"""Live check CHK-417E7063 (Sunrise, Jamie Singh; references Sarah Brown and Mark Lee).

The fixtures are the reference transcripts as stored on the live call attempts.
"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from app.api import _stages
from app.llm import InterviewExtract, QuoteRef
from app.metrics import stage_spans
from app.models import Event
from app.supervision import supervision_said, supervisor_confirmed
from app.workflow import positive_evidence

FIXTURES = Path(__file__).parent / "fixtures"
MARK = json.loads((FIXTURES / "chk_417e7063_mark_stored.json").read_text())
SARAH = json.loads((FIXTURES / "chk_417e7063_sarah_stored.json").read_text())
JAMIE = "Jamie Singh"


def test_mark_said_he_was_the_direct_supervisor_through_the_transcriber_garble():
    """Mark said "I was Jamie's direct supervisor"; Deepgram wrote "I was team is direct supervisor" and the
    agent, hearing a clear answer, asked no yes/no follow-up."""
    assert any(line["text"].startswith("I was team is direct supervisor") for line in MARK)
    assert supervision_said(MARK, JAMIE) is True
    assert supervisor_confirmed(MARK, JAMIE) is True


def test_sarah_is_still_confirmed():
    assert supervision_said(SARAH, JAMIE) is True


def _said(text: str) -> list[dict]:
    return [
        {"t_seconds": 10.0, "speaker": "agent", "text": "Did you supervise Jamie Singh directly?"},
        {"t_seconds": 14.0, "speaker": "reference", "text": text},
    ]


@pytest.mark.parametrize(
    "text, said",
    [
        ("I was Jamie's direct supervisor.", True),
        ("I was Jamie Singh's manager on that unit.", True),
        ("I supervised Jamie Singh for two years.", True),
        ("I directly supervised Jamie.", True),
        ("Jamie reported to me.", True),
        ("Jamie Singh reported directly to me.", True),
        ("I was not Jamie's direct supervisor.", False),
        ("I wasn't Jamie's manager, we were peers.", False),
    ],
)
def test_the_candidate_s_name_counts_like_a_pronoun(text, said):
    assert supervision_said(_said(text), JAMIE) is said


def test_another_person_s_name_does_not_count():
    assert supervision_said(_said("Priya reported to me, not this candidate."), JAMIE) is not True


def _mark_extract(**overrides) -> InterviewExtract:
    fields = {
        "would_rehire": "yes",
        "concrete_examples": [
            QuoteRef(quote="Jamie built a balance program for a stroke patient who went from a to a cane in 6 weeks.", t_seconds=0),
            QuoteRef(quote="came in during the storm as well when the hospital required", t_seconds=0),
            QuoteRef(quote="She covered every holiday shift without being asked.", t_seconds=0),
        ],
        **overrides,
    }
    return InterviewExtract(**fields)


def test_positive_evidence_quotes_mark_s_examples_and_his_yes_to_rehire():
    evidence = positive_evidence(_mark_extract(), MARK)
    assert [item["kind"] for item in evidence] == ["example", "example", "rehire"]
    assert evidence[0]["t_seconds"] == pytest.approx(153.08)
    assert evidence[1]["quote"].startswith("Yeah. That is, like, on deep terminal.") or "storm" in evidence[1]["quote"]
    assert evidence[2] == {"kind": "rehire", "quote": "Absolutely. I would love to hear them.", "t_seconds": pytest.approx(138.98)}
    assert all("holiday" not in item["quote"] for item in evidence), "an example the reference never said is not shown"


def test_positive_evidence_skips_the_rehire_line_unless_the_answer_was_yes_and_never_shows_redactions():
    redacted = [{**line, "text": "[redacted]"} if "stroke patient" in line["text"] else line for line in MARK]
    evidence = positive_evidence(_mark_extract(would_rehire="hesitant"), redacted)
    assert [item["kind"] for item in evidence] == ["example"]
    assert "[redacted]" not in evidence[0]["quote"]


def _event(id_: int, at: str, to: str) -> Event:
    return Event(id=id_, check_id="CHK-417E7063", type="state_changed", created_at=datetime.fromisoformat(at), payload={"to": to})


# The state changes exactly as stored (UTC). Sarah was booked for 8:46 PM ET and Mark for 9:00 PM ET.
TIMELINE = [
    _event(48, "2026-12-07 00:08:08.193930", "awaiting_references"),
    _event(54, "2026-12-07 00:10:07.373810", "contacting_references"),
    _event(62, "2026-12-07 00:10:41.774163", "scheduled"),
    _event(63, "2026-12-07 01:47:46.087029", "interviewing"),
    _event(66, "2026-12-07 01:50:40.819713", "scheduled"),
    _event(71, "2026-12-07 02:00:01.084847", "interviewing"),
    _event(74, "2026-12-07 02:03:03.751731", "reporting"),
    _event(75, "2026-12-07 02:03:04.782620", "completed"),
]


def test_scheduled_is_the_wait_for_both_booked_calls():
    """The stepper's 1h 46m for Scheduled is right: the check waited from 00:10 to Sarah's 01:47 call, then from
    the end of her call to Mark's 02:00 call. The whole check ran 00:08 to 02:03."""
    stages = {stage.state: stage.seconds for stage in _stages("completed", stage_spans(TIMELINE, datetime(2026, 12, 7, 3)))}
    assert stages["scheduled"] == 5824 + 560
    assert stages["interviewing"] == 174 + 182
    assert stages["awaiting_references"] + stages["contacting_references"] == 153
    assert stages["completed"] == 0, "a finished check does not keep adding time to Completed"
    assert abs(sum(stages.values()) - (TIMELINE[-1].created_at - TIMELINE[0].created_at).total_seconds()) < 8
