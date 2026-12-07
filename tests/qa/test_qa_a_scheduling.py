"""A. Scheduling: a reference's reply to the "Hi Dana..." text, the confirmation, and the call firing on time."""

from datetime import timedelta

import pytest
from sqlmodel import select

from app import db, scheduler
from app.clock import as_utc, now
from app.db import get_session, init_db
from app.models import Check, Message, Reference
from app.workflow import handle_reference_message, run_due

from .harness import attempts, contacted, et, fires_at, last_text, local, messages, reply

# (case id, reply, clock override, expected call time, phrases the confirmation must contain)
TIMES = [
    ("now", "now", None, et(12, 9, 10, 1), ["calling you now"]),
    ("call me now", "call me now", None, et(12, 9, 10, 1), ["calling you now"]),
    ("ready", "ready", None, et(12, 9, 10, 1), ["calling you now"]),
    ("3pm", "3pm", None, et(12, 9, 15), ["Wed Dec 9, 3:00 PM EST"]),
    ("3:30 pm", "3:30 pm", None, et(12, 9, 15, 30), ["Wed Dec 9, 3:30 PM EST"]),
    ("15:00", "15:00", None, et(12, 9, 15), ["Wed Dec 9, 3:00 PM EST"]),
    ("at 3 (ambiguous)", "at 3", None, et(12, 9, 15), ["Wed Dec 9, 3:00 PM EST", "as 3:00 PM"]),
    ("3pm when it is already 4pm", "3pm", et(12, 9, 16), et(12, 10, 15), ["Thu Dec 10, 3:00 PM EST", "already passed"]),
    ("tomorrow at 10am", "tomorrow at 10am", None, et(12, 10, 10), ["Thu Dec 10, 10:00 AM EST"]),
    ("Tuesday 2pm", "Tuesday 2pm", None, et(12, 15, 14), ["Tue Dec 15, 2:00 PM EST"]),
    ("next Monday morning", "next Monday morning", None, et(12, 14, 10), ["Mon Dec 14, 10:00 AM EST", '"morning"']),
    ("Dec 9 at 11", "Dec 9 at 11", None, et(12, 9, 11), ["Wed Dec 9, 11:00 AM EST"]),
    ("in 30 minutes", "in 30 minutes", None, et(12, 9, 10, 30), ["Wed Dec 9, 10:30 AM EST"]),
    ("in an hour", "in an hour", None, et(12, 9, 11), ["Wed Dec 9, 11:00 AM EST"]),
    ("in 2 hrs", "in 2 hrs", None, et(12, 9, 12), ["Wed Dec 9, 12:00 PM EST"]),
    ("after lunch", "after lunch", None, et(12, 9, 13), ["Wed Dec 9, 1:00 PM EST", '"after lunch"']),
    ("end of day", "end of day", None, et(12, 9, 16), ["Wed Dec 9, 4:00 PM EST", '"end of day"']),
    ("anytime tomorrow", "anytime tomorrow", None, et(12, 10, 9), ["Thu Dec 10, 9:00 AM EST", '"anytime tomorrow"']),
    ("8pm (outside the window)", "8pm", None, et(12, 10, 9), ["Thu Dec 10, 9:00 AM EST", "outside our calling hours", "reply with another time"]),
    ("Saturday 10am (weekend)", "Saturday 10am", None, et(12, 14, 9), ["Mon Dec 14, 9:00 AM EST", "outside our calling hours", "reply with another time"]),
    ("yesterday", "yesterday", None, et(12, 9, 10, 1), ["already passed", "reply with another time"]),
    ("9am when it is 4pm", "9am", et(12, 9, 16), et(12, 10, 9), ["Thu Dec 10, 9:00 AM EST", "already passed"]),
    ("2pm PST", "2pm PST", None, et(12, 9, 17), ["Wed Dec 9, 2:00 PM PST"]),
    ("2pm Pacific", "2pm Pacific", None, et(12, 9, 17), ["Wed Dec 9, 2:00 PM PST"]),
    ("2pm my time", "2pm my time", None, et(12, 9, 14), ["Wed Dec 9, 2:00 PM EST"]),
    ("can't talk this week", "can't talk this week", None, et(12, 14, 9), ["Mon Dec 14, 9:00 AM EST", "next week"]),
    ("call next week", "call next week", None, et(12, 14, 9), ["Mon Dec 14, 9:00 AM EST", "next week"]),
]


@pytest.mark.parametrize("body,moment,expected,phrases", [case[1:] for case in TIMES], ids=[case[0] for case in TIMES])
def test_reply_is_scheduled_confirmed_and_fires_on_time(qa, clock, body, moment, expected, phrases):
    if moment:
        clock.set(moment)
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, body)
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        tz = ref.time_zone or "America/New_York"
        text = last_text(session, check.check_id, dana.ref_id)
        scheduled = as_utc(ref.scheduled_at) if ref.scheduled_at and ref.status == "scheduled" else None
        fired = fires_at(session, clock, dana.ref_id, scheduled) if scheduled else "not scheduled"
        when = f"now {local(moment)}" if moment else "now Wed 10:00 EST"
        qa(
            input=f'"{body}" ({when})',
            expected=f"call {local(expected, tz)}; fires exactly then; SMS has {phrases}",
            actual=f"call {local(scheduled, tz)}; {fired}; SMS: {text}",
        )
        assert scheduled == expected
        assert fired == "exact"
        for phrase in phrases:
            assert phrase.lower() in text.lower()


def test_reschedule_replaces_the_job_and_the_old_time_never_fires(qa, clock):
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        reply(session, "Dana 3pm")
        reply(session, "actually make it 4pm")
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        scheduled = as_utc(ref.scheduled_at) if ref.scheduled_at else None
        clock.set(et(12, 9, 15))
        run_due(session)
        at_three = len(attempts(session, dana.ref_id))
        fired = fires_at(session, clock, dana.ref_id, et(12, 9, 16)) if scheduled == et(12, 9, 16) else "not moved"
        clock.set(et(12, 9, 16, 30))
        run_due(session)
        total = len(attempts(session, dana.ref_id))
        qa(
            input='"Dana 3pm", then "actually make it 4pm"',
            expected="one job at Wed 16:00; nothing at 15:00; exactly one call",
            actual=f"job {local(scheduled)}; calls at 15:00: {at_three}; 16:00: {fired}; total calls {total}; SMS: {last_text(session, check.check_id, dana.ref_id)}",
        )
        assert scheduled == et(12, 9, 16)
        assert at_three == 0
        assert fired == "exact"
        assert total == 1


# (case id, first reply, reschedule reply, clock, expected call time or None if unchanged, phrases the last SMS must contain)
RESCHEDULES = [
    ("reschedule 9pm to 8:53pm (live CHK-417E7063)", "9pm", "Can I reschedule 9pm call to 8:53pm", None, et(12, 9, 20, 53), ["Scheduled", "8:53 PM"]),
    ("move it from 3 to 4pm", "3pm", "move it from 3 to 4pm", None, et(12, 9, 16), ["Scheduled", "4:00 PM"]),
    ("not 2pm, 3pm please", "2pm", "not 2pm, 3pm please", None, et(12, 9, 15), ["Scheduled", "3:00 PM"]),
    ("change my 10am to 11:30", "10am", "change my 10am to 11:30", et(12, 9, 9), et(12, 9, 11, 30), ["Scheduled", "11:30 AM"]),
    ("change my 10am to 11:30, booked tomorrow", "tomorrow 10am", "change my 10am to 11:30", None, et(12, 10, 11, 30), ["Thu Dec 10, 11:30 AM"]),
    ("3pm again leaves the booking", "3pm", "3pm is fine", None, None, ["Still booked for Wed Dec 9, 3:00 PM EST"]),
    ("old time named as the new one", "9pm", "can we do 9pm instead of 8:53", None, None, ["Still booked for", "9:00 PM"]),
]


@pytest.mark.parametrize("first,second,moment,expected,phrases", [case[1:] for case in RESCHEDULES], ids=[case[0] for case in RESCHEDULES])
def test_reschedule_with_two_times_books_the_new_one(qa, clock, monkeypatch, first, second, moment, expected, phrases):
    monkeypatch.setenv("DEMO_IGNORE_CALL_WINDOW", "1")
    if moment:
        clock.set(moment)
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, first)
        session.expire_all()
        before = as_utc(session.get(Reference, dana.ref_id).scheduled_at)
        handle_reference_message(session, dana.ref_id, second)
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        after = as_utc(ref.scheduled_at)
        text = last_text(session, check.check_id, dana.ref_id)
        qa(
            input=f'"{first}", then "{second}"',
            expected=f"call {local(expected) if expected else 'unchanged at ' + local(before)}; SMS has {phrases}",
            actual=f"call {local(after)}; SMS: {text}",
        )
        assert ref.status == "scheduled"
        assert after == (expected or before)
        for phrase in phrases:
            assert phrase.lower() in text.lower()
        if expected:
            assert "still booked" not in text.lower()


def test_two_times_with_no_cue_asks_which_one_and_books_nothing(qa, clock, monkeypatch):
    monkeypatch.setenv("DEMO_IGNORE_CALL_WINDOW", "1")
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, "3pm or 8:53pm")
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        text = last_text(session, check.check_id, dana.ref_id)
        qa(input='"3pm or 8:53pm" (nothing booked yet)', expected='no booking; SMS "Did you mean 8:53 PM?"', actual=f"status {ref.status}; SMS: {text}")
        assert ref.status == "contacted" and ref.scheduled_at is None
        assert text.startswith("Did you mean 8:53 PM?")


OPT_OUTS = ["don't call me", "don’t call me", "stop", "STOP"]


@pytest.mark.parametrize("body", OPT_OUTS, ids=OPT_OUTS)
def test_opt_out_declines_without_a_call_and_the_check_asks_for_a_replacement(qa, clock, body):
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        before = len(messages(session, check.check_id, dana.ref_id))
        handle_reference_message(session, dana.ref_id, body)
        for hours in (1, 6, 24):
            clock.set(et(12, 9, 10) + timedelta(hours=hours))
            run_due(session)
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        state = session.get(Check, check.check_id)
        after = len(messages(session, check.check_id, dana.ref_id))
        asked = last_text(session, check.check_id, "candidate")
        qa(
            input=f'"{body}"',
            expected="reference declined; no call; no further texts to the reference; check back to awaiting_references asking the candidate",
            actual=f"status {ref.status}; calls {len(attempts(session, dana.ref_id))}; texts to reference after reply {after - before}; check {state.state} ({state.state_reason}); candidate SMS: {asked[:80]}",
        )
        assert ref.status == "declined"
        assert attempts(session, dana.ref_id) == []
        assert after == before
        assert state.state == "awaiting_references" and state.state_reason == "need_replacement"


WRONG = ["wrong number", "I don't know her"]


@pytest.mark.parametrize("body", WRONG, ids=WRONG)
def test_wrong_person_by_text_is_flagged_and_never_called(qa, clock, body):
    with get_session() as session:
        check, refs = contacted(session)
        dana = refs["Dana"]
        handle_reference_message(session, dana.ref_id, body)
        clock.set(et(12, 10, 10))
        run_due(session)
        session.expire_all()
        ref = session.get(Reference, dana.ref_id)
        state = session.get(Check, check.check_id)
        qa(
            input=f'"{body}"',
            expected="status wrong_person; check flagged wrong_person; no call; candidate asked for a replacement",
            actual=f"status {ref.status}; flags {state.flags}; calls {len(attempts(session, dana.ref_id))}; check {state.state} ({state.state_reason})",
        )
        assert ref.status == "wrong_person"
        assert "wrong_person" in (state.flags or [])
        assert attempts(session, dana.ref_id) == []
        assert state.state == "awaiting_references"


def test_no_reply_sends_reminders_then_marks_unreachable(qa, clock, monkeypatch):
    monkeypatch.setenv("NUDGE_AFTER_SECONDS", "3600")
    with get_session() as session:
        check, refs = contacted(session)
        for hour in (11, 12, 13):
            clock.set(et(12, 9, hour))
            run_due(session)
        session.expire_all()
        reminders = {name: sum("Following up" in m.body for m in messages(session, check.check_id, ref.ref_id)) for name, ref in refs.items()}
        statuses = {name: session.get(Reference, ref.ref_id).status for name, ref in refs.items()}
        state = session.get(Check, check.check_id)
        qa(
            input="no reply; clock advanced 11:00, 12:00, 13:00 (NUDGE_AFTER_SECONDS=3600, max_contact_attempts=3)",
            expected="2 reminders each, then unreachable; check awaiting_references (need_replacement), not sent to review while the candidate's replacement ask is open",
            actual=f"reminders {reminders}; statuses {statuses}; check {state.state} ({state.state_reason})",
        )
        assert reminders == {"Dana": 2, "Chris": 2}
        assert statuses == {"Dana": "unreachable", "Chris": "unreachable"}
        assert state.state == "awaiting_references" and state.state_reason == "need_replacement"


def test_routing_by_name_on_one_test_phone(qa):
    with get_session() as session:
        check, refs = contacted(session)
        reply(session, "Dana 3pm")
        reply(session, "Chris tomorrow 10am")
        session.expire_all()
        dana = session.get(Reference, refs["Dana"].ref_id)
        chris = session.get(Reference, refs["Chris"].ref_id)
        qa(
            input='"Dana 3pm", then "Chris tomorrow 10am" from the same phone',
            expected="Dana Wed 15:00, Chris Thu 10:00",
            actual=f"Dana {local(dana.scheduled_at)}, Chris {local(chris.scheduled_at)}",
        )
        assert as_utc(dana.scheduled_at) == et(12, 9, 15)
        assert as_utc(chris.scheduled_at) == et(12, 10, 10)


def test_unnamed_reply_with_two_references_waiting_asks_which_one(qa):
    with get_session() as session:
        check, refs = contacted(session)
        try:
            reply(session, "3pm")
            error = None
        except LookupError as exc:
            error = str(exc)
        session.expire_all()
        statuses = {name: session.get(Reference, ref.ref_id).status for name, ref in refs.items()}
        latest = session.exec(select(Message).where(Message.check_id == check.check_id, Message.direction == "outbound").order_by(Message.id.desc())).first()
        qa(
            input='"3pm" from the shared phone while Dana and Chris are both waiting',
            expected="nobody scheduled; one SMS asking which reference (names both)",
            actual=f"statuses {statuses}; error {error}; last SMS: {latest.body if latest else ''}",
        )
        assert statuses == {"Dana": "contacted", "Chris": "contacted"}
        assert latest is not None and "Dana" in latest.body and "Chris" in latest.body and "which" in latest.body.lower()


def test_scheduled_call_survives_a_restart_and_fires_once(qa, clock, fresh_database):
    with get_session() as session:
        check, refs = contacted(session)
        dana_id = refs["Dana"].ref_id
        handle_reference_message(session, dana_id, "in 2 hours")
    db.engine.dispose()
    db.engine = None
    scheduler.stop_scheduler()
    init_db(fresh_database)
    scheduler.start_scheduler()
    jobs = [(job.id, job.trigger.interval.total_seconds()) for job in scheduler._scheduler.get_jobs()]
    scheduler.stop_scheduler()
    with get_session() as session:
        scheduled = as_utc(session.get(Reference, dana_id).scheduled_at)
    counts = []
    for moment in (et(12, 9, 11, 59) + timedelta(seconds=59), et(12, 9, 12), et(12, 9, 12) + timedelta(seconds=15), et(12, 9, 12, 30)):
        clock.set(moment)
        scheduler._tick()
        with get_session() as session:
            counts.append(len(attempts(session, dana_id)))
    qa(
        input='"in 2 hours" at 10:00, then the database engine and scheduler are recreated',
        expected="job kept at 12:00; scheduler polls every 15s; calls 0 at 11:59:59, then 1 and stays 1",
        actual=f"job {local(scheduled)}; jobs {jobs}; calls per tick {counts}",
    )
    assert scheduled == et(12, 9, 12)
    assert jobs == [("due", 15.0)]
    assert counts == [0, 1, 1, 1]
