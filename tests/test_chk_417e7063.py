"""Live check CHK-417E7063 (Sunrise, Jamie Singh; references Sarah Brown and Mark Lee).

The fixtures are the reference transcripts as stored on the live call attempts. The check's first rows were
stamped by a host clock running 1h 35m slow, which is why the stepper showed 1h 46m in Scheduled.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.api import _stages
from app.doctor import FAIL, OK, clock_problem, config_report, live_report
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


# The rows written before 01:47 UTC were stamped by a host clock running 1h 35m 03s slow: the first SMS is stored
# at 00:08:08.85 but Twilio created it at 01:43:12, and every early SMS and reply is off by the same amount. From
# Sarah's call on, the rows agree with Twilio and with the time inside Vapi's call ids. These are the real times.
HOST_CLOCK_BEHIND = timedelta(seconds=5703)
STORED_BEFORE_THE_CLOCK_WAS_FIXED = [
    (48, "2026-12-07 00:08:08.193930", "awaiting_references"),
    (54, "2026-12-07 00:10:07.373810", "contacting_references"),
    (62, "2026-12-07 00:10:41.774163", "scheduled"),
]
TIMELINE = [
    *(_event(id_, str(datetime.fromisoformat(at) + HOST_CLOCK_BEHIND), to) for id_, at, to in STORED_BEFORE_THE_CLOCK_WAS_FIXED),
    _event(63, "2026-12-07 01:47:46.087029", "interviewing"),
    _event(66, "2026-12-07 01:50:40.819713", "scheduled"),
    _event(71, "2026-12-07 02:00:01.084847", "interviewing"),
    _event(74, "2026-12-07 02:03:03.751731", "reporting"),
    _event(75, "2026-12-07 02:03:04.782620", "completed"),
]


def test_the_real_timeline_is_a_twenty_minute_check():
    """Started 8:43 PM ET; Sarah booked 8:46 and Mark 9:00. Scheduled is the two short waits for those calls."""
    assert TIMELINE[0].created_at.strftime("%H:%M") == "01:43"
    stages = {stage.state: stage.seconds for stage in _stages("completed", stage_spans(TIMELINE, datetime(2026, 12, 7, 3)))}
    assert stages["scheduled"] == 121 + 560
    assert stages["interviewing"] == 174 + 182
    assert stages["awaiting_references"] + stages["contacting_references"] == 153
    assert stages["completed"] == 0, "a finished check does not keep adding time to Completed"
    total = sum(stages.values())
    assert 19 * 60 < total < 21 * 60
    assert abs(total - (TIMELINE[-1].created_at - TIMELINE[0].created_at).total_seconds()) < 8


def _twilio_account(date_header: str | None):
    def get(url, **kwargs):
        headers = {"date": date_header} if date_header else {}
        return httpx.Response(200, json={"status": "active", "type": "Full"}, headers=headers, request=httpx.Request("GET", url))

    return get


LIVE = {"MESSAGING_MODE": "live", "TWILIO_ACCOUNT_SID": "AC" + "a" * 32, "TWILIO_AUTH_TOKEN": "b" * 32}


def test_a_live_run_on_a_slow_host_clock_is_refused():
    from email.utils import format_datetime

    real = datetime.now(timezone.utc)
    ahead_of_us = _twilio_account(format_datetime(real + HOST_CLOCK_BEHIND, usegmt=True))
    assert clock_problem(LIVE, ahead_of_us) == "this machine's clock is 1h 35m behind Twilio's"
    line = next(line for line in live_report(LIVE, ahead_of_us) if line.item == "clock")
    assert line.status == FAIL and "1h 35m behind" in line.detail

    in_step = _twilio_account(format_datetime(real, usegmt=True))
    assert clock_problem(LIVE, in_step) is None
    assert next(line for line in live_report(LIVE, in_step) if line.item == "clock").status == OK
    assert clock_problem(LIVE, _twilio_account(None)) is None


def test_the_fake_test_clock_is_refused_in_live_mode():
    assert "REFCHECK_NOW" in clock_problem({**LIVE, "REFCHECK_NOW": "2026-12-09T15:00:00+00:00"}, _twilio_account(None))
    line = next(line for line in config_report({**LIVE, "REFCHECK_NOW": "2026-12-09T15:00:00+00:00"}) if line.item == "REFCHECK_NOW")
    assert line.status == FAIL
