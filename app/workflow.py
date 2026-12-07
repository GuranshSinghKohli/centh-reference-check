"""Reference-check flow. Branches on client config, never on a client name."""

from __future__ import annotations

import calendar
import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import update
from sqlalchemy.orm.attributes import set_committed_value
from sqlmodel import Session, select

from app.ats import ats_endpoint, enqueue, retry_pending
from app.channels.email import send_email
from app.channels.sms import record_inbound, send_sms
from app.client_config import ClientConfig, load_client
from app.clock import as_utc, now
from app.guardrail import detect_redactions, scrub_plain, scrub_transcript
from app.llm import ExtractedReference, ExtractedReferenceList, InterviewExtract
from app.models import CallAttempt, Candidate, Check, Message, Reference, ReferenceAssessment
from app.normalize import (
    email_domain_matches_org,
    normalize_email,
    normalize_phone,
    parse_time_zone,
    parse_year_month,
    split_date_range,
    today_from,
    years_within,
    zone_from_area_code,
    zone_label,
)
from app.display import display_quote, display_text
from app.names import mask_names
from app.examples import count_examples
from app.supervision import supervisor_confirmed
from app.report import draft_narrative, keep_findings, locate_quote, recommendation_reasons, signal_rule
from app.samples import sample_reply
from app.scheduling import AmbiguousTime, demo_ignores_call_window, interpret_reply, next_window_open, slot_for_reply, within_call_hours, within_window, zone
from app.scoring import percent_of_achievable, rollup, score_signal, score_source
from app.states import TERMINAL, open_check, record_event, transition
from app.voice.simulate import build as build_simulation
from app.voice.prompt import spoken_company_name
from app.voice.spelling import verify_identity
from app.voice.progress import answered_questions, progress_across_calls, question_texts
from app.voice.prompt import Resume
from app.voice.vapi import VapiError, original_transcript, parse_end_of_call, place_call, wrong_person

log = logging.getLogger("uvicorn.error")
ROOT = Path(__file__).resolve().parent.parent
WORKBOOK = ROOT / "data" / "candidate-export.xlsx"
CHECK_CODE = re.compile(r"check:(CHK-[0-9A-F]+)", re.I)
REF_CODE = re.compile(r"ref:([A-Za-z0-9]+)", re.I)
# Twilio's opt-out keywords count only as the whole message; "end of day" is a time, not END.
DECLINE = re.compile(r"\b(stop|decline|don['’]t call|do not call|remove me|unsubscribe)\b|^\s*(stopall|cancel|end|quit)\s*[.!]*\s*$", re.I)
WRONG_PERSON_TEXT = re.compile(r"\b(wrong (?:number|person)|don['’]?t know (?:her|him|them|who)|never heard of)\b", re.I)
RESCHEDULE = re.compile(r"\b(actually|instead|reschedule|change|move it|make it|push it)\b", re.I)
ACTIVE = {"contacted", "scheduled", "calling", "completed"}
# Automatic call-backs after interruptions; beyond this an operator decides.
MAX_INTERRUPTIONS = 3
# Findings the engine adds itself when the reference's recall disagrees with the candidate's claim.
DATES_MISMATCH_CLAIM = "Recalled dates do not overlap the dates the candidate claimed."
TITLE_MISMATCH_CLAIM = "Recalled role does not match the title the candidate claimed."


class DuplicateActiveCheck(Exception):
    def __init__(self, existing: Check):
        self.existing = existing
        super().__init__(f"{existing.check_id} is already active for {existing.client_id} / {existing.candidate_id}")


class IneligibleCandidate(Exception):
    pass


def _new_check_id(session: Session) -> str:
    while True:
        check_id = f"CHK-{uuid.uuid4().hex[:8].upper()}"
        if session.get(Check, check_id) is None:
            return check_id


def _checks_for(session: Session, client_id: str, candidate_id: str) -> list[Check]:
    return list(
        session.exec(
            select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)
        ).all()
    )


def active_check(session: Session, client_id: str, candidate_id: str) -> Check | None:
    for check in _checks_for(session, client_id, candidate_id):
        if check.state not in TERMINAL:
            return check
    return None


def start_check(session: Session, client_id: str, candidate_id: str, *, commit: bool = True) -> Check:
    config = load_client(client_id)
    candidate = _require_candidate(session, candidate_id)
    if candidate.hiring_stage not in config.eligible_stages:
        raise IneligibleCandidate(f"{candidate_id} is {candidate.hiring_stage}, not an eligible stage")
    existing = active_check(session, config.client_id, candidate.candidate_id)
    if existing is not None:
        raise DuplicateActiveCheck(existing)
    flags = _time_zone_flags(session, candidate)
    check = Check(
        check_id=_new_check_id(session),
        candidate_id=candidate.candidate_id,
        client_id=config.client_id,
        state="awaiting_references",
        flags=flags,
    )
    open_check(session, check)
    if _candidate_channel(candidate, config) is None:
        _to_review(session, check, config, "missing_contact")
    else:
        _send_collect(session, check, candidate, config)
    if commit:
        session.commit()
    return check


def effective_zone(candidate: Candidate, ref: Reference | None = None) -> str:
    if ref and ref.time_zone:
        return ref.time_zone
    return candidate.time_zone or "America/New_York"


def import_workbook(session: Session, client_id: str, path: Path | None = None, *, only: set[str] | None = None) -> dict:
    """Load every candidate. Start checks for eligible ones, or only for the ids in `only`."""
    config = load_client(client_id)
    rows = _read_rows(path or WORKBOOK)
    summary = {
        "client_id": client_id,
        "candidates": 0,
        "checks_started": 0,
        "needs_review": 0,
        "skipped_stage": 0,
        "already_open": 0,
        "not_selected": 0,
    }
    for row in rows:
        summary["candidates"] += 1
        candidate = _upsert_candidate(session, row)
        if only is not None and candidate.candidate_id not in only:
            summary["not_selected"] += 1
            continue
        if candidate.hiring_stage not in config.eligible_stages:
            summary["skipped_stage"] += 1
            continue
        # Re-importing must not re-check someone whose check already finished.
        existing = _checks_for(session, config.client_id, candidate.candidate_id)
        if any(check.state not in {"failed", "cancelled"} for check in existing):
            summary["already_open"] += 1
            continue
        check = start_check(session, config.client_id, candidate.candidate_id, commit=False)
        summary["checks_started"] += 1
        if check.state == "needs_review":
            summary["needs_review"] += 1
    session.commit()
    return summary


def handle_inbound_sms(session: Session, from_number: str, body: str) -> None:
    ref_match = REF_CODE.search(body)
    if ref_match:
        ref = session.get(Reference, ref_match.group(1))
        if ref is not None:
            handle_reference_message(session, ref.ref_id, body, from_number)
            return
    check_match = CHECK_CODE.search(body)
    if check_match:
        handle_candidate_message(session, check_match.group(1), body, from_number)
        return
    try:
        conversation = _open_conversation(session, from_number, body)
    except AmbiguousReply as exc:
        _ask_which_reference(session, exc.refs, body)
        return
    if conversation is None:
        raise LookupError("No open conversation is waiting for a reply from this number.")
    check_id, party = conversation
    if party == "candidate":
        handle_candidate_message(session, check_id, body, from_number)
    else:
        handle_reference_message(session, party, body, from_number)


def _open_conversation(session: Session, from_number: str | None, body: str = "") -> tuple[str, str] | None:
    """Most recent outbound SMS to this number whose party still owes a reply.

    Every text goes to the one test phone, so a reply that names another waiting reference ("Dana, now") goes to them.
    """
    sender = normalize_phone(from_number)
    if not sender:
        return None
    outbound = session.exec(
        select(Message)
        .where(Message.direction == "outbound", Message.channel == "sms")
        .order_by(Message.created_at.desc(), Message.id.desc())
    ).all()
    waiting: list[tuple[str, Reference | None]] = []
    for message in outbound:
        addresses = {normalize_phone(message.address_sent_to), normalize_phone(message.intended_address)}
        if sender not in addresses:
            continue
        check = session.get(Check, message.check_id)
        if check is None:
            continue
        if message.party == "candidate":
            if check.state == "awaiting_references":
                waiting.append((check.check_id, None))
            continue
        ref = session.get(Reference, message.party)
        booked = ref is not None and ref.status == "scheduled" and ref.scheduled_at is not None and as_utc(ref.scheduled_at) > now()
        if ref is not None and (ref.status == "contacted" or booked) and check.state not in TERMINAL:
            waiting.append((check.check_id, ref))
    if not waiting:
        return None
    check_id, ref = waiting[0]
    if ref is None:
        return check_id, "candidate"
    refs = list({other.ref_id: other for _, other in waiting if other is not None}.values())
    named = [other for other in refs if _names_reference(body, other)]
    owing = [other for other in refs if other.status == "contacted"]
    booked_refs = [other for other in refs if other.status == "scheduled"]
    if named:
        chosen = named[0]
    elif RESCHEDULE.search(body) and len(booked_refs) == 1:
        chosen = booked_refs[0]
    elif len(owing) == 1:
        chosen = owing[0]
    elif not owing and len(booked_refs) == 1:
        chosen = booked_refs[0]
    else:
        raise AmbiguousReply(refs)
    return chosen.check_id, chosen.ref_id


class AmbiguousReply(LookupError):
    """Several references share the sending phone and the reply names none of them."""

    def __init__(self, refs: list[Reference]):
        self.refs = refs
        super().__init__("The reply could be from more than one reference.")


def _ask_which_reference(session: Session, refs: list[Reference], body: str) -> None:
    first = refs[0]
    names = " and ".join(ref.name for ref in refs)
    record_event(session, first.check_id, "reply_unrouted", {"body": body[:200], "ref_ids": [ref.ref_id for ref in refs]})
    send_sms(
        session,
        check_id=first.check_id,
        party=first.ref_id,
        intended_address=first.phone,
        body=f'Thanks. This number is waiting to hear from {names}. Which one are you? Reply with your first name and a time, like "{first.name.split()[0]} 3pm".',
    )
    session.commit()


def _names_reference(body: str, ref: Reference) -> bool:
    first = ref.name.split()[0] if ref.name.split() else ""
    return len(first) >= 2 and re.search(rf"\b{re.escape(first)}\b", body, re.I) is not None


def handle_candidate_message(session: Session, check_id: str, body: str, from_number: str | None = None) -> None:
    check = _require_check(session, check_id)
    config = load_client(check.client_id)
    candidate = _require_candidate(session, check.candidate_id)
    channel = "sms" if from_number else (_candidate_channel(candidate, config) or "sms")
    from_address = from_number or (candidate.phone if channel == "sms" else normalize_email(candidate.email))
    record_inbound(session, check_id=check.check_id, party="candidate", from_address=from_address, body=body, channel=channel)
    stated_zone = parse_time_zone(body)
    if stated_zone:
        _save_time_zone(session, check, candidate, stated_zone)
    if check.state != "awaiting_references":
        session.commit()
        return
    parsed = _extract_references(session, check, body)
    parsed = ExtractedReferenceList(references=_resolve_organizations(parsed.references))
    _store_references(session, check, candidate, parsed.references)
    chosen = _fill_references(session, check, config)
    if chosen is None:
        if stated_zone and not parsed.references:
            _acknowledge_time_zone(session, check, candidate, config)
        else:
            _ask_again(session, check, candidate, config)
        session.commit()
        return
    _contact_references(session, check, candidate, config, chosen)
    transition(session, check, "contacting_references", "references_collected")
    record_event(session, check.check_id, "references_collected", {"count": len(chosen)})
    _refresh_schedule_state(session, check, config)
    session.commit()


REPLY_STATUSES = {"contacted", "scheduled"}


def reply_refused(ref: Reference, check: Check) -> str | None:
    """Why a reference's text cannot change anything now, or None while the engine is waiting for it.

    A finished or in-progress reference must not be booked again: "tomorrow 2pm" after the call would dial them twice."""
    if check.state in TERMINAL:
        return f"the check is {check.state.replace('_', ' ')}"
    if ref.status not in REPLY_STATUSES:
        return f"{ref.name} is {ref.status.replace('_', ' ')}"
    return None


def handle_reference_message(session: Session, ref_id: str, body: str, from_number: str | None = None) -> None:
    ref = _require_ref(session, ref_id)
    check = _require_check(session, ref.check_id)
    config = load_client(check.client_id)
    candidate = _require_candidate(session, check.candidate_id)
    record_inbound(session, check_id=check.check_id, party=ref.ref_id, from_address=from_number or ref.phone, body=body)
    refused = reply_refused(ref, check)
    if refused:
        record_event(session, check.check_id, "reference_reply_ignored", {"ref_id": ref.ref_id, "status": ref.status, "check_state": check.state})
        session.commit()
        return
    if WRONG_PERSON_TEXT.search(body):
        ref.status = "wrong_person"
        session.add(ref)
        _flag(check, "wrong_person")
        session.add(check)
        record_event(session, check.check_id, "wrong_person_reported", {"ref_id": ref.ref_id, "channel": "sms"})
        _ensure_coverage(session, check, config, candidate)
        session.commit()
        return
    if DECLINE.search(body):
        ref.status = "declined"
        session.add(ref)
        _ensure_coverage(session, check, config, candidate)
        session.commit()
        return
    stated_zone = _stated_zone(body)
    if stated_zone:
        ref.time_zone = stated_zone
    booked = ref.scheduled_at if ref.status == "scheduled" else None
    try:
        slot = interpret_reply(body, effective_zone(candidate, ref), config.call_window, now(), current=booked)
        when, reason = slot.when, slot.reason
    except AmbiguousTime as unclear:
        send_sms(
            session,
            check_id=check.check_id,
            party=ref.ref_id,
            intended_address=ref.phone,
            body=f"Did you mean {unclear.guess}? Reply with just the time you want. check:{check.check_id} ref:{ref.ref_id}",
        )
        record_event(session, check.check_id, "reply_time_ambiguous", {"ref_id": ref.ref_id, "guess": unclear.guess})
        session.commit()
        return
    except ValueError:
        ref.contact_attempts += 1
        session.add(ref)
        if ref.contact_attempts >= config.max_contact_attempts:
            ref.status = "unreachable"
            _ensure_coverage(session, check, config, candidate)
        else:
            send_sms(
                session,
                check_id=check.check_id,
                party=ref.ref_id,
                intended_address=ref.phone,
                body=(
                    f"Thanks {ref.name.split()[0]}. Reply with a weekday and a time, or say now if you are free. "
                    f"check:{check.check_id} ref:{ref.ref_id}"
                ),
            )
        session.commit()
        return
    ref.status = "scheduled"
    ref.scheduled_at = when
    session.add(ref)
    send_sms(
        session,
        check_id=check.check_id,
        party=ref.ref_id,
        intended_address=ref.phone,
        body=f"{_schedule_text(when, reason, candidate, ref, note=slot.note, stated=bool(stated_zone), window=config.call_window, unchanged=_same_minute(booked, when))} check:{check.check_id} ref:{ref.ref_id}",
    )
    record_event(session, check.check_id, "call_scheduled", {"ref_id": ref.ref_id, "at": when.isoformat(), "reason": reason})
    _refresh_schedule_state(session, check, config)
    session.commit()


def _same_minute(booked: datetime | None, when: datetime) -> bool:
    return booked is not None and as_utc(booked).replace(second=0, microsecond=0) == as_utc(when).replace(second=0, microsecond=0)


def _schedule_text(
    when, reason: str, candidate: Candidate, ref: Reference, *, note: str | None = None, stated: bool = False, window=None, unchanged: bool = False
) -> str:
    if reason == "call_me_now":
        return f"Great, {ref.name.split()[0]} — calling you now."
    tz_name = effective_zone(candidate, ref)
    if stated:
        source = "the time zone you gave"
    else:
        source = "from your area code" if zone_from_area_code(ref.phone) == tz_name else "the candidate's time zone"
    if unchanged:
        return f"Still booked for {_format_local(when, tz_name)} ({zone_label(tz_name)} time, {source}). Reply with another time to change it."
    text = f"Scheduled. We will call around {_format_local(when, tz_name)} ({zone_label(tz_name)} time, {source})"
    if reason in {"next_window", "moved_into_window"}:
        text += ", the earliest time in our calling hours"
    text += "."
    if note:
        text += f" {note}"
    if reason == "moved_into_window" and window is not None:
        days = "weekdays" if window.weekdays_only else "every day"
        text += f" The time you asked for is outside our calling hours ({_hour(window.start_hour)} to {_hour(window.end_hour)}, {days})."
    if reason == "past":
        text += " That time has already passed, so this is the next open time."
    if reason in {"next_window", "moved_into_window", "past"}:
        text += " If that doesn't work, reply with another time."
    return text


_ZONE_AFTER_TIME = re.compile(
    r"\d\s*(?:am|pm|a\.m\.|p\.m\.)?\s+(eastern|central|mountain|arizona|pacific|alaska|hawaii)\b", re.I
)


def _stated_zone(body: str) -> str | None:
    zone_name = parse_time_zone(body)
    if zone_name:
        return zone_name
    word = _ZONE_AFTER_TIME.search(body)
    return parse_time_zone(f"{word.group(1)} time") if word else None


def _hour(value: int) -> str:
    return f"{(value % 12) or 12} {'AM' if value % 24 < 12 else 'PM'}"


def start_call(session: Session, ref_id: str, *, force: bool = False, simulate: bool = False, commit: bool = True) -> CallAttempt | None:
    ref = _require_ref(session, ref_id)
    check = _require_check(session, ref.check_id)
    config = load_client(check.client_id)
    candidate = _require_candidate(session, check.candidate_id)
    if ref.status == "calling":
        existing = _open_attempt(session, ref.ref_id)
        if existing is not None or not force:
            if commit:
                session.commit()
            return existing
    if ref.status not in {"scheduled", "contacted"} and not force:
        if commit:
            session.commit()
        return None
    if not force and ref.scheduled_at and ref.scheduled_at > now():
        if commit:
            session.commit()
        return None
    override = None
    if not within_call_hours(now(), effective_zone(candidate, ref), config.call_window):
        if force:
            override = "operator"
        elif ref.window_override == "operator":
            override = "operator"
        elif demo_ignores_call_window():
            override = "demo"
        else:
            if ref.scheduled_at and ref.scheduled_at <= now():
                ref.scheduled_at = slot_for_reply("now", effective_zone(candidate, ref), config.call_window, now())[0]
                session.add(ref)
            if commit:
                session.commit()
            return None
    live = not simulate and os.getenv("MESSAGING_MODE") == "live"
    if live and not force and _live_call_in_progress(session):
        if commit:
            session.commit()
        return None
    startable = (
        check.state in {"scheduled", "interviewing"}
        or (force and check.state in {"needs_review", "contacting_references"})
        or (check.state == "contacting_references" and ref.status == "scheduled")
    )
    if not startable:
        if commit:
            session.commit()
        return None
    was_scheduled = ref.status == "scheduled"
    if not _claim_for_call(session, ref):
        session.expire(ref)
        if commit:
            session.commit()
        return None
    if check.state == "scheduled":
        transition(session, check, "interviewing", "call_started")
    elif force and check.state == "needs_review":
        transition(session, check, "interviewing", "operator_call")
    elif force and check.state == "contacting_references":
        transition(session, check, "scheduled", "operator_call")
        transition(session, check, "interviewing", "operator_call")
    elif check.state == "contacting_references" and was_scheduled:
        # A reference's own time must not wait for the other references to reply.
        transition(session, check, "scheduled", "call_due")
        transition(session, check, "interviewing", "call_started")
    attempt = CallAttempt(ref_id=ref.ref_id, status="in_progress", started_at=now(), window_override=override)
    session.add(attempt)
    session.flush()
    ref.status = "calling"
    ref.call_attempts += 1
    ref.window_override = override if override == "operator" else None
    session.add(ref)
    record_event(
        session,
        check.check_id,
        "call_started",
        {"ref_id": ref.ref_id, "attempt_id": attempt.id, "forced": force, "window_override": override},
    )
    if live:
        try:
            attempt.vapi_call_id = place_call(
                config=config,
                candidate_name=f"{candidate.first_name} {candidate.last_name}",
                reference_name=ref.name,
                attempt_id=attempt.id or 0,
                organization=ref.organization,
                resume=_resume_plan(session, ref, config),
            )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}" if not isinstance(exc, VapiError) else str(exc)
            record_event(session, check.check_id, "vapi_error", {"ref_id": ref.ref_id, "attempt_id": attempt.id, "error": detail[:300]})
            _fail_call(session, check, ref, config, candidate, attempt, reason=f"vapi_error: {detail}"[:300])
    else:
        attempt.vapi_call_id = f"sim-{attempt.id}"
    session.add(attempt)
    if commit:
        session.commit()
    return attempt


def _claim_for_call(session: Session, ref: Reference) -> bool:
    """Set the reference to calling only if no other session (the scheduler, a "now" text) got there first."""
    claimed = session.execute(
        update(Reference)
        .where(Reference.ref_id == ref.ref_id, Reference.status == ref.status)
        .values(status="calling")
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        return False
    # The row now says calling; without this, setting the status back to its old value later would write nothing.
    set_committed_value(ref, "status", "calling")
    return True


RECALLABLE = {"unreachable", "interrupted"}


def call_again(session: Session, ref_id: str) -> CallAttempt | None:
    """An operator override for a reference the automatic retries gave up on. The limits stay as they are,
    so a failed operator call ends the reference again instead of starting a new round of retries."""
    ref = _require_ref(session, ref_id)
    check = _require_check(session, ref.check_id)
    if ref.status not in RECALLABLE:
        raise ValueError(f"Call again is for only unreachable or interrupted references; {ref.name} is {ref.status.replace('_', ' ')}")
    if check.state in TERMINAL:
        raise ValueError(f"The check is {check.state}")
    record_event(session, check.check_id, "operator_call_again", {"ref_id": ref.ref_id, "previous_status": ref.status})
    ref.status = "scheduled"
    ref.scheduled_at = now()
    ref.window_override = "operator"
    session.add(ref)
    if os.getenv("MESSAGING_MODE") == "live":
        return start_call(session, ref.ref_id, force=True)
    if check.state == "needs_review":
        transition(session, check, "scheduled", "operator_call_again")
    session.commit()
    return None


def call_again_notice(name: str, attempt: CallAttempt | None) -> str:
    if attempt is None:
        return f"Calling {name} again: scheduled now; record the interview to finish it"
    if attempt.status == "failed":
        return f"Calling {name} again failed: {attempt.ended_reason}"
    return f"Calling {name} again on TEST_PHONE (Vapi call {attempt.vapi_call_id})"


def record_simulated_outcome(session: Session, ref_id: str, scenario: str) -> None:
    ref = _require_ref(session, ref_id)
    check = _require_check(session, ref.check_id)
    config = load_client(check.client_id)
    candidate = _require_candidate(session, check.candidate_id)
    attempt = _open_attempt(session, ref.ref_id)
    if attempt is None:
        attempt = start_call(session, ref.ref_id, force=True, simulate=True, commit=False)
    if attempt is None:
        session.commit()
        return
    if scenario == "failed":
        _fail_call(session, check, ref, config, candidate, attempt)
        session.commit()
        return
    extract, transcript = build_simulation(scenario, candidate, ref)
    _finalize(session, check, ref, config, candidate, attempt, extract, transcript, "simulated")
    session.commit()


def handle_vapi_event(session: Session, payload: dict) -> None:
    parsed = parse_end_of_call(payload)
    if parsed is None:
        return
    attempt = _attempt_from_vapi(session, parsed)
    if attempt is not None and attempt.ended_reason == LOST_CALL_REASON:
        # The payload is captured on disk; an operator can re-score or call again.
        late = session.get(Reference, attempt.ref_id)
        if late is not None:
            record_event(session, late.check_id, "late_end_of_call_report", {"ref_id": late.ref_id, "attempt_id": attempt.id})
            session.commit()
        return
    if attempt is None or attempt.status != "in_progress":
        return
    ref = _require_ref(session, attempt.ref_id)
    check = _require_check(session, ref.check_id)
    config = load_client(check.client_id)
    candidate = _require_candidate(session, check.candidate_id)
    attempt.vapi_call_id = attempt.vapi_call_id or parsed["vapi_call_id"]
    attempt.vapi_ended_reason = parsed["vapi_ended_reason"]
    if parsed["outcome"] != "voicemail" and wrong_person(parsed["transcript"], ref.name):
        parsed["outcome"] = "wrong_person"
    calls = [*_partial_transcripts(session, ref.ref_id), parsed["transcript"]]
    transcript = _joined(calls)
    progress = None
    if parsed["outcome"] == "interrupted":
        progress = progress_across_calls(calls, config, reference_name=ref.name, organization=ref.organization)
        if not progress["remaining"]:
            parsed["outcome"] = "completed"
    if parsed["outcome"] != "completed":
        record_event(
            session,
            check.check_id,
            "call_not_completed",
            {"ref_id": ref.ref_id, "attempt_id": attempt.id, "outcome": parsed["outcome"], "vapi_ended_reason": parsed["vapi_ended_reason"]},
        )
        attempt.transcript = scrub_transcript(parsed["transcript"], detect_redactions(parsed["transcript"], allow_llm=False))
        if parsed["outcome"] == "wrong_person":
            _wrong_person(session, check, ref, config, candidate, attempt)
        elif parsed["outcome"] == "interrupted":
            _interrupted_call(session, check, ref, config, candidate, attempt, progress)
        else:
            _fail_call(session, check, ref, config, candidate, attempt, reason=parsed["outcome"])
        session.commit()
        return
    if not os.getenv("OPENAI_API_KEY"):
        _review_unscored_call(session, check, config, attempt, transcript, "missing_openai_key")
        session.commit()
        return
    from app.llm import LLMError, extract_interview_llm

    try:
        extract = extract_with_retry(extract_interview_llm, LLMError, transcript, [question.id for question in config.questions])
    except LLMError as exc:
        record_event(session, check.check_id, "llm_fallback", {"task": "interview_extraction", "error": str(exc), "attempt_id": attempt.id})
        _review_unscored_call(session, check, config, attempt, transcript, "llm_unavailable")
        session.commit()
        return
    _finalize(session, check, ref, config, candidate, attempt, extract, transcript, "completed")
    session.commit()


def _partial_transcripts(session: Session, ref_id: str) -> list[list[dict]]:
    rows = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id, CallAttempt.status == "interrupted").order_by(CallAttempt.id)).all()
    return [row.transcript or [] for row in rows]


def _joined(transcripts: list[list[dict]]) -> list[dict]:
    """One transcript across calls; each later call starts a second after the previous one ended."""
    joined: list[dict] = []
    for transcript in transcripts:
        shift = joined[-1]["t_seconds"] + 1.0 if joined else 0.0
        joined.extend({**line, "t_seconds": line["t_seconds"] + shift} for line in transcript)
    return joined


def _resume_plan(session: Session, ref: Reference, config: ClientConfig) -> Resume | None:
    calls = _partial_transcripts(session, ref.ref_id)
    if not calls:
        return None
    progress = progress_across_calls(calls, config, reference_name=ref.name, organization=ref.organization)
    return Resume(
        skip_name="reference_name" in progress["identified"],
        skip_organization="organization" in progress["identified"],
        remaining=progress["remaining"],
    )


def _review_unscored_call(session: Session, check: Check, config: ClientConfig, attempt: CallAttempt, transcript: list[dict], reason: str) -> None:
    """Interview scoring needs the model. Keep the scrubbed transcript and hand the check to a person."""
    attempt.transcript = scrub_transcript(transcript, detect_redactions(transcript, allow_llm=False))
    attempt.status = "completed"
    attempt.ended_reason = reason
    attempt.ended_at = now()
    ref = _require_ref(session, attempt.ref_id)
    attempt.structured_answers = {"identity": verify_identity(attempt.transcript, reference_name=ref.name, organization=ref.organization)}
    session.add(attempt)
    if ref.status == "calling":
        ref.status = "completed"
        ref.window_override = None
        session.add(ref)
    _to_review(session, check, config, reason)


def cancel_check(session: Session, check_id: str) -> None:
    check = _require_check(session, check_id)
    transition(session, check, "cancelled", "cancelled_by_operator")
    session.commit()


def run_due(session: Session) -> None:
    """One scheduler tick. Each check commits on its own, so a call placed is visible at once and one broken check
    cannot stop the others' calls, nudges or ATS retries."""
    nudge_after = int(os.getenv("NUDGE_AFTER_SECONDS", "3600"))
    moment = now()
    check_ids = session.exec(select(Check.check_id).where(Check.state.not_in(TERMINAL))).all()
    for check_id in check_ids:
        try:
            _run_due_check(session, check_id, nudge_after, moment)
            session.commit()
        except Exception:
            session.rollback()
            log.exception("Scheduler: %s failed this tick; the other checks still ran", check_id)
    try:
        retry_pending(session, lambda client_id: ats_endpoint(load_client(client_id)))
        session.commit()
    except Exception:
        session.rollback()
        log.exception("Scheduler: ATS retries failed this tick")


def _run_due_check(session: Session, check_id: str, nudge_after: int, moment) -> None:
    check = session.get(Check, check_id)
    if check is None or check.state in TERMINAL:
        return
    config = load_client(check.client_id)
    candidate = session.get(Candidate, check.candidate_id)
    if candidate is None:
        return
    if check.state == "awaiting_references":
        _nudge_candidate(session, check, candidate, config, nudge_after, moment)
    for ref in _refs(session, check.check_id):
        if ref.status == "calling":
            _recover_lost_call(session, check, ref, config, candidate, moment)
        if ref.status == "contacted":
            _nudge_reference(session, check, ref, config, nudge_after, moment)
        if ref.status == "scheduled" and ref.scheduled_at and ref.scheduled_at <= moment:
            start_call(session, ref.ref_id, commit=False)


LOST_CALL_REASON = "no_end_of_call_report"


def call_report_timeout() -> timedelta:
    """Vapi ends a call within 10 minutes; a call with no report long after that is lost, not still talking."""
    return timedelta(minutes=int(os.getenv("CALL_REPORT_TIMEOUT_MINUTES", "30")))


def _recover_lost_call(session: Session, check: Check, ref: Reference, config: ClientConfig, candidate: Candidate, moment) -> None:
    """A reference left 'calling' because the end-of-call webhook never came would block the check forever."""
    attempt = _open_attempt(session, ref.ref_id)
    if attempt is not None and as_utc(attempt.started_at) > moment - call_report_timeout():
        return
    if attempt is None:
        ref.status = "scheduled"
        ref.scheduled_at = moment
        session.add(ref)
        record_event(session, check.check_id, "call_status_repaired", {"ref_id": ref.ref_id})
        return
    record_event(session, check.check_id, "call_report_missing", {"ref_id": ref.ref_id, "attempt_id": attempt.id, "vapi_call_id": attempt.vapi_call_id})
    _fail_call(session, check, ref, config, candidate, attempt, reason=LOST_CALL_REASON)


def _read_rows(path: Path) -> list[dict]:
    workbook = load_workbook(path, data_only=True)
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    header = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
    index = {name: position for position, name in enumerate(header)}

    def value(row, column: str) -> str | None:
        cell = row[index[column]] if column in index else None
        if cell is None:
            return None
        text = str(cell).strip()
        return text or None

    parsed = []
    for row in rows[1:]:
        if not row or not row[index["candidate_id"]]:
            continue
        parsed.append(
            {
                "candidate_id": value(row, "candidate_id"),
                "first_name": value(row, "first_name") or "",
                "last_name": value(row, "last_name") or "",
                "email": value(row, "primary_email"),
                "phone": value(row, "primary_phone"),
                "role": value(row, "role") or "",
                "hiring_stage": value(row, "hiring_stage") or "",
                "time_zone": value(row, "time_zone"),
            }
        )
    return parsed


def _upsert_candidate(session: Session, row: dict) -> Candidate:
    issues = []
    if not row["time_zone"]:
        issues.append("missing_time_zone")
    if not row["email"]:
        issues.append("missing_email")
    if not row["phone"]:
        issues.append("missing_phone")
    candidate = session.get(Candidate, row["candidate_id"])
    if candidate is None:
        candidate = Candidate(candidate_id=row["candidate_id"])
    candidate.first_name = row["first_name"]
    candidate.last_name = row["last_name"]
    candidate.email = row["email"]
    candidate.phone = row["phone"]
    candidate.role = row["role"]
    candidate.hiring_stage = row["hiring_stage"]
    if row["time_zone"]:
        candidate.time_zone = row["time_zone"]
        candidate.time_zone_source = "export"
    elif candidate.time_zone_source != "candidate":
        # A blank export must not erase a zone the candidate told us.
        candidate.time_zone = None
        candidate.time_zone_source = None
    candidate.import_issues = issues
    session.add(candidate)
    session.flush()
    return candidate


def _candidate_channel(candidate: Candidate, config: ClientConfig) -> str | None:
    """SMS when the candidate has a phone; email only as the fallback."""
    if "sms" in config.candidate_channels and normalize_phone(candidate.phone):
        return "sms"
    if "email" in config.candidate_channels and normalize_email(candidate.email):
        return "email"
    return None


def _message_candidate(session: Session, check: Check, candidate: Candidate, config: ClientConfig, *, body: str) -> None:
    channel = _candidate_channel(candidate, config)
    if channel == "email":
        send_email(session, check_id=check.check_id, party="candidate", intended_address=normalize_email(candidate.email), body=body)
    elif channel == "sms":
        send_sms(session, check_id=check.check_id, party="candidate", intended_address=candidate.phone, body=body)


TIME_ZONE_FLAGS = {"time_zone_inferred", "time_zone_unknown"}


def _time_zone_flags(session: Session, candidate: Candidate) -> list[str]:
    """Infer a missing zone from the area code. The candidate is still asked to confirm."""
    if candidate.time_zone_source in {"export", "candidate"}:
        return []
    if candidate.time_zone_source != "area_code":
        inferred = zone_from_area_code(candidate.phone)
        if inferred is None:
            return ["time_zone_unknown"]
        candidate.time_zone = inferred
        candidate.time_zone_source = "area_code"
        session.add(candidate)
    return ["time_zone_inferred"]


def _time_zone_ask(check: Check, candidate: Candidate) -> str:
    flags = set(check.flags or [])
    if "time_zone_inferred" in flags:
        return (
            f"Your number looks like {zone_label(candidate.time_zone)} time. Reply with your time zone "
            "if that's wrong (for example: Central time). "
        )
    if "time_zone_unknown" in flags:
        return "Please also tell us your time zone (for example: Central time). "
    return ""


def _save_time_zone(session: Session, check: Check, candidate: Candidate, zone_name: str) -> None:
    previous = candidate.time_zone
    candidate.time_zone = zone_name
    candidate.time_zone_source = "candidate"
    session.add(candidate)
    others = session.exec(
        select(Check).where(Check.candidate_id == candidate.candidate_id, Check.check_id != check.check_id)
    ).all()
    for each in [check, *[other for other in others if other.state not in TERMINAL]]:
        for ref in _refs(session, each.check_id):
            if ref.time_zone in {None, previous} and not zone_from_area_code(ref.phone):
                ref.time_zone = zone_name
                session.add(ref)
        if each is not check and not TIME_ZONE_FLAGS & set(each.flags or []):
            continue
        each.flags = [flag for flag in (each.flags or []) if flag not in TIME_ZONE_FLAGS]
        session.add(each)
        record_event(session, each.check_id, "time_zone_confirmed", {"time_zone": zone_name, "previous": previous})


def _acknowledge_time_zone(session: Session, check: Check, candidate: Candidate, config: ClientConfig) -> None:
    """A reply that only gives a time zone is not a failed reference attempt."""
    _message_candidate(
        session,
        check,
        candidate,
        config,
        body=(
            f"Thanks {candidate.first_name}, we saved {zone_label(candidate.time_zone)} time. "
            f"Next, please send your {config.references_required} references. {PLAIN_ASK} "
            f"check:{check.check_id}"
        ),
    )


PLAIN_ASK = (
    "For each person, send their full name, how they know you (for example, my supervisor), where you worked "
    "together, the months you worked together, and their phone number. Email and your own job title there are optional."
)


def _month(text: str | None) -> str | None:
    match = re.fullmatch(r"\s*(\d{4})-(\d{1,2})\s*", text or "")
    if not match or not 1 <= int(match.group(2)) <= 12:
        return text
    return f"{calendar.month_abbr[int(match.group(2))]} {match.group(1)}"


def _plain_example(config: ClientConfig, candidate_id: str) -> str:
    parsed = _parse_reference_text(sample_reply(config, candidate_id).splitlines()[0]).references
    if not parsed:
        return ""
    item = parsed[0]
    pieces = [f"{item.name} (my {item.relationship or 'supervisor'})" + (f" at {item.organization}" if item.organization else "")]
    if item.claimed_from or item.claimed_to:
        pieces.append(f"{_month(item.claimed_from) or '?'} to {_month(item.claimed_to) or 'now'}")
    pieces.append(item.phone)
    return "For example: " + ", ".join(piece for piece in pieces if piece) + ". "


def _missing_details(ref: Reference) -> list[str]:
    missing = []
    if not ref.organization:
        missing.append("where you worked together")
    if not ref.claimed_from and not ref.claimed_to:
        missing.append("the months you worked together")
    if not ref.phone:
        missing.append("their phone number")
    return missing


def _send_collect(session: Session, check: Check, candidate: Candidate, config: ClientConfig) -> None:
    if check.collect_attempts >= config.max_collect_attempts:
        _to_review(session, check, config, "max_collect_attempts")
        return
    rules = [f"Please reply with {config.references_required} references."]
    if config.require_supervisor:
        rules.append("At least one must have supervised you.")
    if config.max_years_since_worked_together:
        rules.append(
            f"Each person should have worked with you in the last {config.max_years_since_worked_together} years."
        )
    body = (
        f"Hi {candidate.first_name}, {config.display_name} is completing your reference check. "
        + " ".join(rules)
        + f" {PLAIN_ASK} "
        + _plain_example(config, candidate.candidate_id)
        + _time_zone_ask(check, candidate)
        + f"Keep this code in the reply: check:{check.check_id}"
    )
    _message_candidate(session, check, candidate, config, body=body)
    check.collect_attempts += 1
    check.updated_at = now()
    session.add(check)


def _ask_again(session: Session, check: Check, candidate: Candidate, config: ClientConfig) -> None:
    refs = _refs(session, check.check_id)
    problems = []
    usable = [ref for ref in refs if ref.status in ACTIVE or ref.status == "collected"]
    rejected = [ref for ref in refs if ref.status == "rejected" and ref.name not in {other.name for other in usable}]
    no_phone = [ref for ref in rejected if not normalize_phone(ref.phone)]
    too_old = [ref for ref in rejected if ref not in no_phone]
    if len(usable) + len(no_phone) < config.references_required:
        problems.append(f"So far we have {len(usable)} of the {config.references_required} references we need.")
    if config.require_supervisor and not any(ref.is_supervisor for ref in usable + no_phone):
        problems.append("At least one should be someone who supervised you.")
    for ref in no_phone:
        problems.append(f"For {ref.name}, please add their phone number.")
    for ref in too_old:
        years = config.max_years_since_worked_together
        problems.append(f"{ref.name} worked with you more than {years} years ago; we need people from the last {years} years.")
    for ref in usable:
        if missing := _missing_details(ref):
            problems.append(f"For {ref.name}, please add {' and '.join(missing)}.")
    detail = " ".join(problems) or "We couldn't read those details."
    if check.collect_attempts >= config.max_collect_attempts:
        _to_review(session, check, config, "max_collect_attempts")
        return
    _message_candidate(
        session,
        check,
        candidate,
        config,
        body=f"Thanks {candidate.first_name}. {detail} {PLAIN_ASK} check:{check.check_id}",
    )
    check.collect_attempts += 1
    session.add(check)


def _parse_reference_text(body: str) -> ExtractedReferenceList:
    found: list[ExtractedReference] = []
    for raw_line in re.split(r"[\n]+", body):
        line = re.sub(r"^\d+[\).\]]\s*", "", raw_line.strip())
        if not line or line.lower().startswith("example:") or line.count("|") < 6:
            continue
        parts = [part.strip() for part in line.split("|")]
        start, end = split_date_range(parts[5])
        if not parts[0]:
            continue
        relationship = parts[1]
        supervisor_flag = parts[2].lower()
        is_supervisor = supervisor_flag in {"yes", "y", "true", "supervisor"} or "supervisor" in relationship.lower()
        found.append(
            ExtractedReference(
                name=parts[0],
                relationship=relationship,
                is_supervisor=is_supervisor,
                claimed_title=parts[3] or None,
                organization=parts[4] or None,
                claimed_from=start,
                claimed_to=end,
                phone=parts[6],
                email=parts[7] if len(parts) > 7 and parts[7] else None,
            )
        )
    return ExtractedReferenceList(references=found)


def _extract_references(session: Session, check: Check, body: str) -> ExtractedReferenceList:
    """Rules first. The model only sees replies the rules could not read, and its output is checked against the text."""
    ruled = _parse_reference_text(body)
    # Without a phone-length digit run nothing could pass validation, so skip the model call.
    if ruled.references or not os.getenv("OPENAI_API_KEY") or len(re.sub(r"\D", "", body)) < 10:
        return ruled
    from app.llm import LLMError, extract_references_llm

    try:
        extracted = extract_references_llm(body)
    except LLMError as exc:
        record_event(session, check.check_id, "llm_fallback", {"task": "reference_extraction", "error": str(exc)})
        return ruled
    checked = [_with_roles(_grounded(item, body), body) for item in extracted.references]
    record_event(
        session,
        check.check_id,
        "llm_references_extracted",
        {"count": len(checked), "phones_dropped": sum(1 for before, after in zip(extracted.references, checked) if before.phone != after.phone)},
    )
    return ExtractedReferenceList(references=checked)


_UNIT_WORDS = (
    r"\d+\s*(?:north|south|east|west|[nsew])|[npcs]?icu|ccu|ed|er|or|pacu|l\s*&\s*d|labor and delivery|"
    r"med[- ]?surg(?:ical)?|tele(?:metry)?|step[- ]?down|emergency department|"
    r"[\w&' -]*\b(?:unit|ward|floor|wing|department|dept\.?)"
)
_UNIT = re.compile(rf"^(?:{_UNIT_WORDS})$", re.I)
_TRAILING_UNIT = re.compile(rf"^(?P<org>.+?)\s+(?P<unit>{_UNIT_WORDS})$", re.I)
_SAME_ORG = re.compile(
    r"^(?:at\s+|on\s+)?(?:the\s+)?same\s+(?:hospital|place|facility|company|employer|clinic|org(?:anization)?|system|site|job)$|^(?:same|there)$",
    re.I,
)
_SAME_UNIT = re.compile(r"^(?:on\s+)?(?:the\s+)?same\s+(?:unit|floor|ward|department|team)$", re.I)


def _resolve_organizations(items: list[ExtractedReference]) -> list[ExtractedReference]:
    """Keep the employer in organization and wards in unit; 'same hospital' means the previous employer."""
    resolved: list[ExtractedReference] = []
    previous_org: str | None = None
    previous_unit: str | None = None
    for item in items:
        org_parts: list[str] = []
        unit = None
        same_org = same_unit = rewritten = False
        for field, text in (("organization", item.organization), ("unit", item.unit)):
            for part in re.split(r"\s*[,;/]\s*|\s+-\s+", text or ""):
                part = part.strip()
                if not part:
                    continue
                if _SAME_UNIT.match(part):
                    same_org = same_unit = rewritten = True
                elif _SAME_ORG.match(part):
                    same_org = rewritten = True
                elif field == "unit" or _UNIT.match(part):
                    unit = unit or part
                    rewritten = rewritten or field == "organization"
                elif match := _TRAILING_UNIT.match(part):
                    org_parts.append(match.group("org"))
                    unit = unit or match.group("unit")
                    rewritten = True
                else:
                    org_parts.append(part)
        if rewritten:
            organization = ", ".join(org_parts) or (previous_org if same_org else None)
        else:
            organization = (item.organization or "").strip() or None
        if same_unit and not unit:
            unit = previous_unit
        resolved.append(item.model_copy(update={"organization": organization, "unit": unit}))
        previous_org = organization or previous_org
        previous_unit = unit or previous_unit
    return resolved


_RELATIONSHIPS = {
    "supervisor": True, "manager": True, "nurse manager": True, "boss": True, "director": True, "team lead": True,
    "lead": True, "coworker": False, "co-worker": False, "colleague": False, "peer": False, "preceptor": False,
    "mentor": False, "teammate": False,
}


def reference_roles(body: str, name: str) -> dict | None:
    """Read 'Name, charge nurse (my supervisor)' from the candidate's own words."""
    match = re.search(rf"{re.escape(name)}\s*,\s*(?P<head>[^,\n]+)", body, re.I)
    if not match:
        return None
    head = re.split(r"\s+(?:at|on|in|from)\s+", match.group("head").strip(), maxsplit=1, flags=re.I)[0]
    noted = re.search(r"\((?:(?:my|her|his|their|the)\s+)?(?P<rel>[^)]+)\)", head)
    title = re.sub(r"\([^)]*\)", "", head).strip(" -") or None
    relationship = noted.group("rel").strip().lower() if noted else None
    if title and title.lower().removeprefix("my ").strip() in _RELATIONSHIPS:
        relationship, title = relationship or title.lower().removeprefix("my ").strip(), None
    if relationship is None and title is None:
        return None
    return {
        "relationship": relationship,
        "reference_title": title,
        "is_supervisor": _RELATIONSHIPS.get(relationship or "", False),
    }


def _with_roles(item: ExtractedReference, body: str) -> ExtractedReference:
    """The model has put the reference's own title in claimed_title; the candidate's words decide."""
    roles = reference_roles(body, item.name)
    if not roles:
        return item
    update = {key: value for key, value in roles.items() if value is not None and key != "is_supervisor"}
    if roles["relationship"] is not None:
        update["is_supervisor"] = roles["is_supervisor"] or ("supervis" in roles["relationship"])
    title = (update.get("reference_title") or item.reference_title or "").lower()
    if title and (item.claimed_title or "").strip().lower() == title:
        update["claimed_title"] = None
    return item.model_copy(update=update)


def _grounded(item: ExtractedReference, body: str) -> ExtractedReference:
    """Keep a phone or email only if it is in the candidate's own words."""
    digits = re.sub(r"\D", "", body)
    phone = normalize_phone(item.phone)
    if phone is None or phone[-10:] not in digits:
        item = item.model_copy(update={"phone": ""})
    if item.email and item.email.lower() not in body.lower():
        item = item.model_copy(update={"email": None})
    return item


def _store_references(session: Session, check: Check, candidate: Candidate, extracted: list[ExtractedReference]) -> None:
    existing = _refs(session, check.check_id)
    known_phones = {normalize_phone(ref.phone) for ref in existing}
    for item in extracted:
        phone = normalize_phone(item.phone)
        if phone and phone in known_phones:
            continue
        ref = Reference(
            ref_id=uuid.uuid4().hex[:12],
            check_id=check.check_id,
            name=item.name,
            phone=item.phone,
            email=normalize_email(item.email),
            relationship=item.relationship,
            is_supervisor=item.is_supervisor,
            organization=item.organization,
            unit=item.unit,
            reference_title=item.reference_title,
            claimed_title=item.claimed_title,
            claimed_from=item.claimed_from,
            claimed_to=item.claimed_to,
            email_domain_matches_org=email_domain_matches_org(item.email, item.organization),
            time_zone=zone_from_area_code(item.phone) or candidate.time_zone,
            status="collected",
        )
        equals, ring = _contact_risk(session, ref, candidate)
        if equals or ring:
            _flag(check, "self_contact" if equals else "reference_ring")
            if equals and ring:
                _flag(check, "reference_ring")
        session.add(ref)
        if phone:
            known_phones.add(phone)
    session.flush()


def _fill_references(session: Session, check: Check, config: ClientConfig) -> list[Reference] | None:
    refs = _refs(session, check.check_id)
    today = today_from(now())
    already = [ref for ref in refs if ref.status in ACTIVE]
    pool = []
    for ref in refs:
        if ref.status in ACTIVE or ref.status in {"declined", "unreachable", "calling"}:
            continue
        ok, reason = _acceptable(ref, config, today)
        if ok:
            ref.status = "collected"
            pool.append(ref)
        else:
            ref.status = "rejected"
            record_event(session, check.check_id, "reference_rejected", {"ref_id": ref.ref_id, "reason": reason})
        session.add(ref)
    need = config.references_required - len(already)
    if need <= 0 and _supervisor_ok(config, already):
        return []
    pool.sort(key=lambda ref: (0 if ref.is_supervisor else 1, _date_desc(ref.claimed_to)))
    if config.require_supervisor and not _supervisor_ok(config, already) and not any(ref.is_supervisor for ref in pool):
        return None
    chosen: list[Reference] = []
    for ref in pool:
        if len(chosen) >= need:
            break
        chosen.append(ref)
    if len(chosen) < max(need, 0):
        return None
    if config.require_supervisor and not _supervisor_ok(config, already + chosen):
        return None
    return chosen


def _acceptable(ref: Reference, config: ClientConfig, today: date) -> tuple[bool, str]:
    if config.max_years_since_worked_together is not None:
        if not years_within(ref.claimed_to, today, config.max_years_since_worked_together):
            return False, "outside_recency_window"
    if not normalize_phone(ref.phone):
        return False, "missing_phone"
    return True, ""


def _supervisor_ok(config: ClientConfig, refs: list[Reference]) -> bool:
    if not config.require_supervisor:
        return True
    return any(ref.is_supervisor for ref in refs)


def _contact_references(session: Session, check: Check, candidate: Candidate, config: ClientConfig, chosen: list[Reference]) -> None:
    for ref in chosen:
        ref.status = "contacted"
        ref.contact_attempts += 1
        session.add(ref)
        disclosure = ""
        if config.disclose_ai_and_recording:
            disclosure = "An AI assistant will call, and the call is recorded. "
        send_sms(
            session,
            check_id=check.check_id,
            party=ref.ref_id,
            intended_address=ref.phone,
            body=(
                f"Hi {ref.name.split()[0]}, {config.display_name} is checking a reference for "
                f"{candidate.first_name} {candidate.last_name}. {disclosure}"
                "Reply with a time to talk, or say now if you are free. "
                f"check:{check.check_id} ref:{ref.ref_id}"
            ),
        )


def _refresh_schedule_state(session: Session, check: Check, config: ClientConfig) -> None:
    refs = [ref for ref in _refs(session, check.check_id) if ref.status in ACTIVE]
    if len(refs) < config.references_required or not _supervisor_ok(config, refs):
        return
    if any(ref.status == "calling" for ref in refs):
        return
    if any(ref.status == "contacted" for ref in refs):
        return
    pending = any(ref.status == "scheduled" for ref in refs)
    done = all(ref.status == "completed" for ref in refs)
    if pending and check.state == "contacting_references":
        transition(session, check, "scheduled", "references_scheduled")
    elif pending and check.state == "interviewing":
        transition(session, check, "scheduled", "waiting_for_next_call")
    elif done:
        _try_finish(session, check, config)


def _finalize(
    session: Session,
    check: Check,
    ref: Reference,
    config: ClientConfig,
    candidate: Candidate,
    attempt: CallAttempt,
    extract: InterviewExtract,
    transcript: list[dict],
    ended_reason: str,
) -> None:
    attempt.status = "completed"
    attempt.ended_at = now()
    attempt.ended_reason = ended_reason
    _score_call(session, check, ref, config, candidate, attempt, extract, transcript)
    ref.status = "completed"
    ref.window_override = None
    session.add(ref)
    finished = _try_finish(session, check, config)
    if not finished:
        _refresh_schedule_state(session, check, config)
        _status_sms(session, check, candidate, config)


EXTRACTION_INCOMPLETE = "extraction incomplete, kept previous answers"
REHIRE_QUESTION = re.compile(r"\brehire\b|\bwork with .{0,40}\bagain\b", re.I)
MAX_POSITIVE_EXAMPLES = 3


def positive_evidence(extract: InterviewExtract, clean: list[dict]) -> list[dict]:
    """The strongest good words on the call: its verified examples and a yes to rehire, each quoted from the
    redacted transcript so a clean report still shows what it rests on."""
    items: list[dict] = []
    seen: set[str] = set()
    for example in extract.concrete_examples:
        quote = locate_quote(example.quote, clean)
        if quote is None or "[redacted]" in quote or quote.lower() in seen:
            continue
        seen.add(quote.lower())
        items.append({"kind": "example", "quote": quote, "t_seconds": _said_at(quote, clean, example.t_seconds)})
    items = items[:MAX_POSITIVE_EXAMPLES]
    if extract.would_rehire == "yes":
        for index, line in enumerate(clean):
            if line.get("speaker") != "agent" or not REHIRE_QUESTION.search(line.get("text") or ""):
                continue
            reply = next((later for later in clean[index + 1 :] if later.get("speaker") == "reference"), None)
            text = (reply or {}).get("text") or ""
            if text.strip() and "[redacted]" not in text:
                items.append({"kind": "rehire", "quote": text, "t_seconds": float(reply.get("t_seconds") or 0)})
            break
    return items


def _said_at(quote: str, transcript: list[dict], fallback: float) -> float:
    wanted = " ".join(re.findall(r"[a-z0-9]+", quote.lower()))[:40]
    for line in transcript:
        if line.get("speaker") == "reference" and wanted and wanted in " ".join(re.findall(r"[a-z0-9]+", (line.get("text") or "").lower())):
            return float(line.get("t_seconds") or 0)
    return float(fallback or 0)


def _reference_spoke(transcript: list[dict]) -> bool:
    return any(line.get("speaker") == "reference" and (line.get("text") or "").strip() for line in transcript)


def _extraction_empty(extract: InterviewExtract, transcript: list[dict], previous: dict) -> bool:
    """No answers although the reference spoke, or no findings where the last score had some.

    No findings on its own is the usual result of a good reference, so it is not a reason to ask again."""
    answered = any((text or "").strip() for text in extract.answer_map().values())
    return _reference_spoke(transcript) and (not answered or (not extract.findings and bool(previous.get("findings"))))


def extract_with_retry(
    extract_interview_llm, LLMError, transcript: list[dict], question_ids: list[str], previous: dict | None = None
) -> InterviewExtract:
    """The model sometimes returns no answers for a call that has them: ask once more and keep the fuller result."""
    first = extract_interview_llm(transcript, question_ids)
    if not _extraction_empty(first, transcript, previous or {}):
        return first
    try:
        retry = extract_interview_llm(transcript, question_ids)
    except LLMError:
        return first

    def fullness(extract: InterviewExtract) -> tuple[bool, bool]:
        return any((text or "").strip() for text in extract.answer_map().values()), bool(extract.findings)

    return retry if fullness(retry) > fullness(first) else first


def _score_call(
    session: Session,
    check: Check,
    ref: Reference,
    config: ClientConfig,
    candidate: Candidate,
    attempt: CallAttempt,
    extract: InterviewExtract,
    transcript: list[dict],
    *,
    rescoring: bool = False,
) -> None:
    """Score one finished call and store its assessment. Sends nothing and changes no state."""
    previous = attempt.structured_answers or {}
    answers = {key: scrub_plain(value) for key, value in extract.answer_map().items()}
    incomplete = []
    if _reference_spoke(transcript) and not any((text or "").strip() for text in answers.values()) and previous.get("answers"):
        answers = dict(previous["answers"])
        incomplete.append("answers")
    redactions = detect_redactions(transcript)
    clean = scrub_transcript(transcript, redactions)
    findings = [item.model_dump() for item in extract.findings]
    example_count = count_examples([item.quote for item in extract.concrete_examples], transcript)
    supervisor = supervisor_confirmed(transcript, f"{candidate.first_name} {candidate.last_name}")
    equals, ring = _contact_risk(session, ref, candidate)
    if equals:
        _flag(check, "self_contact")
    if ring:
        _flag(check, "reference_ring")
    identity = verify_identity(clean, reference_name=ref.name, organization=ref.organization)
    mismatch = any(item["status"] == "mismatch" for item in identity.values())
    if mismatch:
        _flag(check, "identity_mismatch")
    answered = {qid for qid, text in answers.items() if (text or "").strip()}
    answered.update(answered_questions(transcript, question_texts(config)))
    if extract.would_rehire != "unknown":
        answered.add("rehire")
    unanswered = [question.id for question in config.questions if question.required and question.id not in answered]
    source = score_source(
        relationship_confirmed=extract.relationship_confirmed,
        claimed_from=ref.claimed_from,
        claimed_to=ref.claimed_to,
        recalled_from=scrub_plain(extract.recalled_from),
        recalled_to=scrub_plain(extract.recalled_to),
        claimed_title=ref.claimed_title,
        recalled_title=scrub_plain(extract.recalled_title),
        supervisor_confirmed=supervisor,
        email_domain_matches_org=ref.email_domain_matches_org,
        concrete_examples=example_count,
        equals_candidate_contact=equals,
        reference_ring=ring,
        identity_mismatch=mismatch,
        unanswered=unanswered,
        high_min=config.confidence.high_min,
        medium_min=config.confidence.medium_min,
    )
    if source.dates_overlap is False:
        _flag(check, "dates_mismatch")
        _attach_finding(
            findings,
            clean,
            extract.recalled_from or extract.recalled_to or "",
            DATES_MISMATCH_CLAIM,
        )
    if source.title_match is False:
        _attach_finding(
            findings,
            clean,
            extract.recalled_title or "",
            TITLE_MISMATCH_CLAIM,
        )
    allowed, near = _known_names(session, check, config, candidate)
    allowed.update(item["value"] for item in identity.values() if item["value"])
    def shown(items: list[dict]) -> list[dict]:
        """Findings whose quote the reference said, with the model's claim held to the same guardrail as the quote."""
        claimed = [{**item, "claim": scrub_plain(display_text(item.get("claim") or "")) or ""} for item in items]
        usable = [item for item in claimed if item["claim"].replace("[redacted]", "").strip()]
        return [
            {**item, "claim": mask_names(item["claim"], allowed, near), "quote": mask_names(display_quote(item["quote"], clean), allowed, near)}
            for item in keep_findings(usable, clean)
        ]

    positive = [
        {**item, "quote": mask_names(item["quote"], allowed, near)} for item in positive_evidence(extract, clean)
    ]
    kept = shown(findings)
    if _reference_spoke(transcript) and not kept and previous.get("findings"):
        kept = shown(previous["findings"])
        if kept:
            incomplete.append("findings")
    note = EXTRACTION_INCOMPLETE if incomplete else None
    if note:
        record_event(session, check.check_id, "extraction_incomplete", {"ref_id": ref.ref_id, "kept_previous": incomplete})
    signal, signal_reasons = score_signal(
        red_flags=list(extract.red_flags),
        would_rehire=extract.would_rehire,
        mostly_generic=extract.mostly_generic,
    )
    attempt.transcript = clean
    attempt.recalled_title = scrub_plain(extract.recalled_title)
    attempt.recalled_from = scrub_plain(extract.recalled_from)
    attempt.recalled_to = scrub_plain(extract.recalled_to)
    attempt.relationship_confirmed = extract.relationship_confirmed
    attempt.supervisor_confirmed = supervisor
    attempt.structured_answers = {
        "would_rehire": extract.would_rehire,
        "red_flags": list(extract.red_flags),
        "mostly_generic": extract.mostly_generic,
        "answers": answers,
        "findings": kept,
        "evidence": positive,
        "extraction_note": note,
        "name_spellings": [item.model_dump() for item in extract.name_spellings],
        "unconfirmed_names": [item.name for item in extract.name_spellings if not item.confirmed],
        "identity": identity,
        "source_score": source.score,
        "source_level": source.level,
        "unanswered": unanswered,
    }
    session.add(attempt)
    assessment = ReferenceAssessment(
        ref_id=ref.ref_id,
        call_attempt_id=attempt.id,
        source_score=source.score,
        source_achievable=source.achievable,
        source_level=source.level,
        source_reasons=source.reasons,
        candidate_signal=signal,
        signal_reasons=signal_reasons,
        findings=[{**item, "ref_id": ref.ref_id, "ref_name": _listed_name(identity, ref)} for item in kept],
        redactions=[{"category": item["category"], "t_seconds": item["t_seconds"], "ref_id": ref.ref_id} for item in redactions],
    )
    session.add(assessment)
    if not rescoring:
        for item in redactions:
            record_event(
                session,
                check.check_id,
                "redaction",
                {"category": item["category"], "t_seconds": item["t_seconds"], "ref_id": ref.ref_id},
            )
    record_event(session, check.check_id, "assessment_recorded", {"ref_id": ref.ref_id, "source_level": source.level, "signal": signal})


RESCORABLE = {"completed", "needs_review"}


def _outcome(check: Check) -> dict:
    return {"source": check.source_confidence, "signal": check.candidate_signal, "result": check.overall_recommendation}


def rescore_check(session: Session, check_id: str) -> dict:
    """Re-run extraction, scoring, the report and the ATS update from the stored transcripts. Places no call, sends no SMS."""
    from app.llm import LLMError, extract_interview_llm

    check = _require_check(session, check_id)
    if check.state not in RESCORABLE:
        raise ValueError(f"Not re-scored: the check is {check.state.replace('_', ' ')}")
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("Not re-scored: extraction needs OPENAI_API_KEY")
    try:
        return _rescore(session, check, extract_interview_llm, LLMError)
    except Exception as exc:
        # Nothing half-scored is kept, but the failure is: an operator must be able to see why nothing changed.
        session.rollback()
        detail = str(exc) if isinstance(exc, ValueError) else f"Not re-scored: {type(exc).__name__}: {exc}"
        log.warning("Re-score of %s failed: %s", check_id, detail)
        record_event(session, check_id, "rescore_failed", {"error": detail[:300]})
        session.commit()
        raise ValueError(detail[:300]) from exc


def rescore_transcript(session: Session, ref: Reference) -> tuple[list[dict], str]:
    """What a re-score reads: Vapi's original transcript, as the live path did, when every call's original can still be
    found; otherwise the stored transcript, which was scrubbed by the guardrail as it was when the call ended."""
    rows = session.exec(
        select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id, CallAttempt.status.in_(["interrupted", "completed"])).order_by(CallAttempt.id)
    ).all()
    completed = [row for row in rows if row.status == "completed"]
    last = completed[-1]
    # Already the whole interview: a call that finished an interrupted one stored both calls joined.
    stored = (last.transcript or [], "stored transcript (scrubbed when the call ended)")
    originals, origins = [], set()
    for row in [row for row in rows if row.status == "interrupted" and row.id < last.id] + [last]:
        found = original_transcript(row.vapi_call_id)
        if found is None:
            return stored
        originals.append(found[0])
        origins.add(found[1])
    return _joined(originals), f"original Vapi transcript ({', '.join(sorted(origins))})"


def _rescore(session: Session, check: Check, extract_interview_llm, LLMError) -> dict:
    config = load_client(check.client_id)
    candidate = _require_candidate(session, check.candidate_id)
    scored = []
    origins = {}
    for ref in _refs(session, check.check_id):
        attempts = session.exec(
            select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id, CallAttempt.status == "completed").order_by(CallAttempt.id)
        ).all()
        if ref.status != "completed" or not attempts or not attempts[-1].transcript:
            continue
        attempt = attempts[-1]
        transcript, origins[ref.ref_id] = rescore_transcript(session, ref)
        try:
            extract = extract_with_retry(
                extract_interview_llm, LLMError, transcript, [question.id for question in config.questions], attempt.structured_answers
            )
        except LLMError as exc:
            raise ValueError(f"Not re-scored: extraction failed ({exc})") from exc
        _score_call(session, check, ref, config, candidate, attempt, extract, transcript, rescoring=True)
        scored.append(ref)
    if not scored:
        raise ValueError("Not re-scored: no completed call has a stored transcript")
    before = _outcome(check)
    session.flush()
    report = _assemble_report(session, check, config, [ref for ref in _refs(session, check.check_id) if ref.status == "completed"])
    check.report = report
    check.source_confidence = report["source_confidence"]
    check.candidate_signal = report["candidate_signal"]
    check.overall_recommendation = report["overall_recommendation"]
    session.add(check)
    enqueue(session, check, config)
    after = _outcome(check)
    record_event(
        session,
        check.check_id,
        "rescored_by_operator",
        {"references": [ref.ref_id for ref in scored], "before": before, "after": after, "transcripts": origins},
    )
    session.commit()
    log.info("Re-scored %s: %s", check.check_id, after)
    return after


def _known_names(session: Session, check: Check, config: ClientConfig, candidate: Candidate) -> tuple[set[str], list[str]]:
    """Names from records and spelling: the only names report text may carry.

    The second list holds the people whose misheard spellings should be masked anywhere in a sentence.
    """
    allowed = {f"{candidate.first_name} {candidate.last_name}", config.display_name, spoken_company_name(), "Centh"}
    near = [candidate.first_name, candidate.last_name]
    for ref in _refs(session, check.check_id):
        allowed.update(filter(None, [ref.name, ref.organization, ref.unit]))
        near.extend(ref.name.split())
        attempt = _latest_attempt(session, ref.ref_id)
        identity = ((attempt.structured_answers or {}).get("identity") if attempt else None) or {}
        allowed.update(item["value"] for item in identity.values() if item.get("value"))
    return allowed, near


def _listed_name(identity: dict, ref: Reference) -> str:
    """The spelled name when it confirms the listing; the candidate's listing when the spelling contradicts it."""
    item = identity["reference_name"]
    return ref.name if item["status"] == "mismatch" else item["value"] or ref.name


def _identity_of(attempt: CallAttempt | None, ref: Reference) -> dict:
    identity = ((attempt.structured_answers or {}).get("identity") if attempt else None) or {}
    return {
        "reference_name": identity.get("reference_name") or {"value": ref.name, "status": "unconfirmed"},
        "organization": identity.get("organization") or {"value": ref.organization, "status": "unconfirmed"},
    }


def _try_finish(session: Session, check: Check, config: ClientConfig) -> bool:
    if check.state != "interviewing":
        return False
    refs = [ref for ref in _refs(session, check.check_id) if ref.status in ACTIVE or ref.status == "completed"]
    refs = [ref for ref in refs if ref.status != "declined"]
    if len(refs) < config.references_required or any(ref.status != "completed" for ref in refs):
        return False
    if not _supervisor_ok(config, refs):
        return False
    transition(session, check, "reporting", "assembling_report")
    report = _assemble_report(session, check, config, refs)
    check.report = report
    check.source_confidence = report["source_confidence"]
    check.candidate_signal = report["candidate_signal"]
    check.overall_recommendation = report["overall_recommendation"]
    session.add(check)
    transition(session, check, "completed", "report_ready")
    enqueue(session, check, config)
    candidate = _require_candidate(session, check.candidate_id)
    _message_candidate(
        session,
        check,
        candidate,
        config,
        body=(
            f"{config.references_required} of {config.references_required} references complete. "
            f"The hiring team has the report. check:{check.check_id}"
        ),
    )
    return True


def _assemble_report(session: Session, check: Check, config: ClientConfig, refs: list[Reference]) -> dict:
    rows = []
    findings = []
    redactions = []
    for ref in refs:
        assessment = _latest_assessment(session, ref.ref_id)
        attempt = _latest_attempt(session, ref.ref_id)
        if assessment is None:
            continue
        identity = _identity_of(attempt, ref)
        rows.append(
            {
                "ref_id": ref.ref_id,
                "name": _listed_name(identity, ref),
                "name_status": identity["reference_name"]["status"],
                "organization": ref.organization if identity["organization"]["status"] == "mismatch" else identity["organization"]["value"],
                "organization_status": identity["organization"]["status"],
                "spelled_name": identity["reference_name"]["value"] if identity["reference_name"]["status"] == "mismatch" else None,
                "spelled_organization": identity["organization"]["value"] if identity["organization"]["status"] == "mismatch" else None,
                "source_score": assessment.source_score,
                "source_achievable": assessment.source_achievable or 100,
                "source_percent": percent_of_achievable(assessment.source_score, assessment.source_achievable),
                "source_level": assessment.source_level,
                "source_reasons": assessment.source_reasons,
                "candidate_signal": assessment.candidate_signal,
                "signal_reasons": assessment.signal_reasons,
                "claimed_title": ref.claimed_title,
                "claimed_from": ref.claimed_from,
                "claimed_to": ref.claimed_to,
                "recalled_title": attempt.recalled_title if attempt else None,
                "recalled_from": attempt.recalled_from if attempt else None,
                "recalled_to": attempt.recalled_to if attempt else None,
                "title_match": None if _reason_has(assessment.source_reasons, "title check not applicable") else _reason_has(assessment.source_reasons, "recalled title matches"),
                "title_check": "not applicable" if _reason_has(assessment.source_reasons, "title check not applicable") else "applied",
                "dates_overlap": _reason_has(assessment.source_reasons, "recalled dates overlap"),
                "dates_mismatch": _reason_has(assessment.source_reasons, "recalled dates do not overlap"),
                "reference_ring": _reason_has(assessment.source_reasons, "used across candidates"),
                "relationship_confirmed": bool(attempt and attempt.relationship_confirmed),
                "supervisor_confirmed": bool(attempt and attempt.supervisor_confirmed),
                "email_domain_matches_org": ref.email_domain_matches_org,
                "unanswered": ((attempt.structured_answers or {}).get("unanswered") or []) if attempt else [],
                "extraction_note": (attempt.structured_answers or {}).get("extraction_note") if attempt else None,
            }
        )
        findings.extend(assessment.findings or [])
        redactions.extend(assessment.redactions or [])
    source, signal, recommendation = rollup(
        [row["source_level"] for row in rows],
        [row["candidate_signal"] for row in rows],
        config.mixed_signal,
    )
    if any("mismatch" in (row["name_status"], row["organization_status"]) or row["reference_ring"] for row in rows):
        recommendation = "review"
    reasons = recommendation_reasons(rows)
    rule = signal_rule(rows, config.display_name, config.mixed_signal)
    if rule and config.mixed_signal == "review":
        reasons.append(rule.split(". ")[0])
    if config.date_mismatch == "review":
        for row in rows:
            if row["dates_mismatch"]:
                recommendation = "review"
                reasons.append(f"{row['name']}'s recalled dates do not overlap the candidate's claim")
    candidate = _require_candidate(session, check.candidate_id)
    report = {
        "narrative": "",
        "source_confidence": source,
        "candidate_signal": signal,
        "overall_recommendation": recommendation,
        "reasons": reasons,
        "signal_rule": rule,
        "references": rows,
        "findings": findings,
        "redactions": [{"category": item["category"], "t_seconds": item["t_seconds"]} for item in redactions],
    }
    allowed, _ = _known_names(session, check, config, candidate)
    report["narrative"] = draft_narrative(candidate, report, allowed)
    return report


def retry_delay(config: ClientConfig) -> timedelta:
    """RETRY_DELAY_SECONDS (for demos) overrides the client's retry_delay_minutes."""
    raw = os.getenv("RETRY_DELAY_SECONDS", "").strip()
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 0
    if seconds > 0:
        return timedelta(seconds=seconds)
    return timedelta(minutes=config.retry_delay_minutes)


def _fail_call(session: Session, check: Check, ref: Reference, config: ClientConfig, candidate: Candidate, attempt: CallAttempt, reason: str = "no_answer") -> None:
    attempt.status = "failed"
    attempt.ended_reason = reason
    attempt.ended_at = now()
    session.add(attempt)
    if ref.call_attempts < config.max_call_attempts:
        _schedule_retry(session, check, ref, config, candidate, attempt, reason)
        return
    ref.status = "unreachable"
    ref.window_override = None
    session.add(ref)
    _ensure_coverage(session, check, config, candidate)


def _schedule_retry(session: Session, check: Check, ref: Reference, config: ClientConfig, candidate: Candidate, attempt: CallAttempt, reason: str) -> None:
    ref.status = "scheduled"
    tz_name = effective_zone(candidate, ref)
    when = now() + retry_delay(config)
    if not attempt.window_override and not within_window(when, tz_name, config.call_window):
        when = next_window_open(when, tz_name, config.call_window)
    ref.scheduled_at = when
    session.add(ref)
    record_event(
        session,
        check.check_id,
        "call_retry_scheduled",
        {"ref_id": ref.ref_id, "attempt_id": attempt.id, "at": when.isoformat(), "reason": reason, "window_override": attempt.window_override},
    )
    if check.state == "interviewing":
        transition(session, check, "scheduled", "retry_call")


def _interrupted_call(session: Session, check: Check, ref: Reference, config: ClientConfig, candidate: Candidate, attempt: CallAttempt, progress: dict) -> None:
    """The reference picked up and talked, so this is not an unanswered call: keep what they said and call back."""
    attempt.status = "interrupted"
    attempt.ended_reason = "interrupted"
    attempt.ended_at = now()
    attempt.structured_answers = {"progress": progress}
    session.add(attempt)
    ref.call_attempts = max(0, ref.call_attempts - 1)
    interruptions = len(_partial_transcripts(session, ref.ref_id))
    if interruptions <= MAX_INTERRUPTIONS:
        _schedule_retry(session, check, ref, config, candidate, attempt, "interrupted")
        return
    ref.status = "interrupted"
    ref.window_override = None
    session.add(ref)
    _ensure_coverage(session, check, config, candidate)


def _wrong_person(session: Session, check: Check, ref: Reference, config: ClientConfig, candidate: Candidate, attempt: CallAttempt) -> None:
    """The number does not reach the reference; calling it again would bother the same stranger."""
    attempt.status = "failed"
    attempt.ended_reason = "wrong_person"
    attempt.ended_at = now()
    session.add(attempt)
    ref.status = "wrong_person"
    ref.window_override = None
    session.add(ref)
    _flag(check, "wrong_person")
    session.add(check)
    _ensure_coverage(session, check, config, candidate)


def _ensure_coverage(session: Session, check: Check, config: ClientConfig, candidate: Candidate) -> None:
    refs = [ref for ref in _refs(session, check.check_id) if ref.status in ACTIVE]
    if len(refs) >= config.references_required and _supervisor_ok(config, refs):
        _refresh_schedule_state(session, check, config)
        return
    if check.state == "awaiting_references":
        # The candidate already has an open ask for replacements; their nudges and max_collect_attempts decide.
        return
    if check.state == "interviewing":
        _to_review(session, check, config, "not_enough_references")
        return
    if check.collect_attempts < config.max_collect_attempts and check.state in {"contacting_references", "scheduled"}:
        if check.state == "scheduled":
            transition(session, check, "contacting_references", "need_replacement")
        transition(session, check, "awaiting_references", "need_replacement")
        _send_collect(session, check, candidate, config)
        return
    if check.state in {"contacting_references", "scheduled", "awaiting_references"}:
        _to_review(session, check, config, "not_enough_references")


def _status_sms(session: Session, check: Check, candidate: Candidate, config: ClientConfig) -> None:
    if _candidate_channel(candidate, config) is None:
        return
    done = len([ref for ref in _refs(session, check.check_id) if ref.status == "completed"])
    _message_candidate(
        session,
        check,
        candidate,
        config,
        body=f"{done} of {config.references_required} references complete. check:{check.check_id}",
    )


def _nudge_candidate(session: Session, check: Check, candidate: Candidate, config: ClientConfig, nudge_after: int, moment) -> None:
    last = _last_outbound(session, check.check_id, "candidate")
    if last is None or (moment - last.created_at).total_seconds() < nudge_after:
        return
    if check.collect_attempts >= config.max_collect_attempts:
        _to_review(session, check, config, "max_collect_attempts")
        return
    _send_collect(session, check, candidate, config)


def _nudge_reference(session: Session, check: Check, ref: Reference, config: ClientConfig, nudge_after: int, moment) -> None:
    last = _last_outbound(session, check.check_id, ref.ref_id)
    if last is None or (moment - last.created_at).total_seconds() < nudge_after:
        return
    if ref.contact_attempts >= config.max_contact_attempts:
        ref.status = "unreachable"
        session.add(ref)
        candidate = session.get(Candidate, check.candidate_id)
        if candidate:
            _ensure_coverage(session, check, config, candidate)
        return
    ref.contact_attempts += 1
    session.add(ref)
    send_sms(
        session,
        check_id=check.check_id,
        party=ref.ref_id,
        intended_address=ref.phone,
        body=(
            f"Following up for {config.display_name}. Reply with a time, or say now if you are free. "
            f"check:{check.check_id} ref:{ref.ref_id}"
        ),
    )


def _to_review(session: Session, check: Check, config: ClientConfig, reason: str) -> None:
    if check.state == "needs_review":
        check.state_reason = reason
        session.add(check)
        return
    if check.state in {"completed", "failed", "cancelled"}:
        return
    transition(session, check, "needs_review", reason)
    enqueue(session, check, config)


def _contact_risk(session: Session, ref: Reference, candidate: Candidate) -> tuple[bool, bool]:
    phone = normalize_phone(ref.phone)
    email = normalize_email(ref.email)
    equals = bool(phone and phone == normalize_phone(candidate.phone)) or bool(
        email and email == normalize_email(candidate.email)
    )
    return equals, bool(contact_matches(session, ref, candidate.candidate_id))


def contact_matches(session: Session, ref: Reference, candidate_id: str | None = None) -> list[dict]:
    """Other candidates' checks where this phone or email appears, as a reference or as the candidate."""
    if candidate_id is None:
        own = session.get(Check, ref.check_id)
        candidate_id = own.candidate_id if own else None
    phone = normalize_phone(ref.phone)
    email = normalize_email(ref.email)

    def matched(other_phone: str | None, other_email: str | None) -> str | None:
        same = [kind for kind, ok in (("phone", phone and normalize_phone(other_phone) == phone), ("email", email and normalize_email(other_email) == email)) if ok]
        return " and ".join(same) or None

    found: dict[str, dict] = {}

    def add(check: Check | None, how: str, as_what: str) -> None:
        if check is None or check.candidate_id == candidate_id or check.check_id in found:
            return
        other = session.get(Candidate, check.candidate_id)
        found[check.check_id] = {
            "check_id": check.check_id,
            "candidate_id": check.candidate_id,
            "candidate_name": f"{other.first_name} {other.last_name}" if other else check.candidate_id,
            "matched": how,
            "as": as_what,
        }

    for other in session.exec(select(Reference)).all():
        if other.ref_id != ref.ref_id and (how := matched(other.phone, other.email)):
            add(session.get(Check, other.check_id), how, "reference")
    for other in session.exec(select(Candidate)).all():
        if other.candidate_id != candidate_id and (how := matched(other.phone, other.email)):
            checks = session.exec(select(Check).where(Check.candidate_id == other.candidate_id)).all()
            for check in checks:
                add(check, how, "candidate")
            if not checks:
                found[f"candidate:{other.candidate_id}"] = {
                    "check_id": None,
                    "candidate_id": other.candidate_id,
                    "candidate_name": f"{other.first_name} {other.last_name}",
                    "matched": how,
                    "as": "candidate",
                }
    return sorted(found.values(), key=lambda item: item["check_id"] or "")


def _attach_finding(findings: list[dict], transcript: list[dict], needle: str, claim: str) -> None:
    if not needle:
        return
    needles = [needle.lower()]
    year_month = parse_year_month(needle)
    if year_month:
        # The extract says "2016-01"; the reference said "January 2016".
        month = calendar.month_name[year_month[1]]
        needles += [f"{month} {year_month[0]}".lower(), f"{month[:3]} {year_month[0]}".lower()]
    for line in transcript:
        text = line.get("text") or ""
        if any(item in text.lower() for item in needles) and line.get("speaker") == "reference":
            findings.append(
                {
                    "claim": claim,
                    "quote": text,
                    "t_seconds": line.get("t_seconds"),
                    "sentiment": "neutral",
                }
            )
            return


def _flag(check: Check, flag: str) -> None:
    flags = list(check.flags or [])
    if flag not in flags:
        flags.append(flag)
        check.flags = flags


def _format_local(moment, tz_name: str) -> str:
    from datetime import timezone

    aware = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    local = aware.astimezone(zone(tz_name))
    hour = local.strftime("%I").lstrip("0") or "12"
    return local.strftime(f"%a %b {local.day}, {hour}:%M %p %Z")


def _date_desc(value: str | None) -> str:
    if not value:
        return "0"
    return "".join(str(9 - int(ch)) if ch.isdigit() else ch for ch in value)


def _reason_has(reasons: list[str], needle: str) -> bool:
    return any(needle in reason for reason in reasons)


def _refs(session: Session, check_id: str) -> list[Reference]:
    return list(session.exec(select(Reference).where(Reference.check_id == check_id)).all())


def _latest_assessment(session: Session, ref_id: str) -> ReferenceAssessment | None:
    rows = session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == ref_id)).all()
    if not rows:
        return None
    return sorted(rows, key=lambda row: row.id or 0)[-1]


def _latest_attempt(session: Session, ref_id: str) -> CallAttempt | None:
    rows = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id)).all()
    if not rows:
        return None
    return sorted(rows, key=lambda row: row.id or 0)[-1]


def _live_call_in_progress(session: Session) -> bool:
    """Every live call rings TEST_PHONE, so a second one would only hear a busy line.

    Same timeout as the lost-call recovery: a shorter one would let a second call ring while the first is unresolved."""
    since = now() - call_report_timeout()
    rows = session.exec(
        select(CallAttempt).where(CallAttempt.status == "in_progress", CallAttempt.started_at >= since)
    ).all()
    return any(row.vapi_call_id and not row.vapi_call_id.startswith("sim-") for row in rows)


def _open_attempt(session: Session, ref_id: str) -> CallAttempt | None:
    rows = session.exec(
        select(CallAttempt).where(CallAttempt.ref_id == ref_id, CallAttempt.status == "in_progress")
    ).all()
    return rows[-1] if rows else None


def _attempt_from_vapi(session: Session, parsed: dict) -> CallAttempt | None:
    # Vapi's call id is unique across databases; our attempt id is only a fallback.
    if parsed.get("vapi_call_id"):
        rows = session.exec(select(CallAttempt).where(CallAttempt.vapi_call_id == parsed["vapi_call_id"])).all()
        if rows:
            return rows[-1]
    if parsed.get("attempt_id"):
        attempt = session.get(CallAttempt, parsed["attempt_id"])
        if attempt is not None and attempt.vapi_call_id in {None, parsed.get("vapi_call_id")}:
            return attempt
    return None


def _last_outbound(session: Session, check_id: str, party: str):
    rows = session.exec(
        select(Message).where(Message.check_id == check_id, Message.party == party, Message.direction == "outbound")
    ).all()
    if not rows:
        return None
    return sorted(rows, key=lambda row: row.created_at)[-1]


def _require_check(session: Session, check_id: str) -> Check:
    check = session.get(Check, check_id)
    if check is None:
        raise LookupError(check_id)
    return check


def _require_candidate(session: Session, candidate_id: str) -> Candidate:
    candidate = session.get(Candidate, candidate_id)
    if candidate is None:
        raise LookupError(candidate_id)
    return candidate


def _require_ref(session: Session, ref_id: str) -> Reference:
    ref = session.get(Reference, ref_id)
    if ref is None:
        raise LookupError(ref_id)
    return ref
