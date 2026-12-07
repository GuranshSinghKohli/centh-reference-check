"""Read-only JSON for the Next.js dashboard, plus actions that call the same workflow functions as the desk."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlmodel import select

from app.channels.sms import messaging_mode, test_phone
from app.client_config import ClientConfig, list_clients, load_client
from app.clock import as_utc, now
from app.db import get_session
from app.metrics import average_seconds, stage_spans
from app.models import AtsOutbox, CallAttempt, Candidate, Check, Event, Message, Reference, ReferenceAssessment
from app.samples import sample_reply
from app.scheduling import within_window
from app.scoring import percent_of_achievable, score_breakdown
from app.states import TERMINAL
from app.web import PIPELINE, SCENARIOS, _call_summary, _checks
from app.workflow import (
    DATES_MISMATCH_CLAIM,
    RECALLABLE,
    TITLE_MISMATCH_CLAIM,
    DuplicateActiveCheck,
    IneligibleCandidate,
    call_again,
    call_again_notice,
    cancel_check,
    rescore_check,
    contact_matches,
    effective_zone,
    handle_candidate_message,
    handle_reference_message,
    import_workbook,
    record_simulated_outcome,
    reply_refused,
    start_call,
    start_check,
)

router = APIRouter(prefix="/api", tags=["api"])

VERIFY_CLAIMS = {DATES_MISMATCH_CLAIM, TITLE_MISMATCH_CLAIM}


# ---------- response models ----------


class Meta(BaseModel):
    mode: Literal["live", "simulated"]
    test_phone: str
    mock_ats_url: str
    desk_url: str
    pipeline: list[str]
    scenarios: list[dict[str, str]]


class StuckCheck(BaseModel):
    check_id: str
    candidate_name: str
    client_id: str
    state: str
    state_reason: Optional[str]
    age_seconds: int


class StageAverage(BaseModel):
    state: str
    seconds: int


class Overview(BaseModel):
    total_checks: int
    active_checks: int
    completed_today: int
    checks_by_state: dict[str, int]
    clear_count: int
    review_count: int
    review_percent: Optional[int]
    avg_time_to_clear_seconds: Optional[int]
    confidence_distribution: dict[str, int]
    signal_distribution: dict[str, int]
    time_in_stage: list[StageAverage]
    needs_attention: list[StuckCheck]


class CheckRow(BaseModel):
    check_id: str
    candidate_id: str
    candidate_name: str
    role: str
    client_id: str
    client_name: str
    state: str
    state_reason: Optional[str]
    source_confidence: Optional[str]
    candidate_signal: Optional[str]
    overall_recommendation: Optional[str]
    flags: list[str]
    stuck: bool
    age_seconds: int
    created_at: datetime
    updated_at: datetime


class CandidateInfo(BaseModel):
    candidate_id: str
    first_name: str
    last_name: str
    full_name: str
    role: str
    hiring_stage: str
    phone: Optional[str]
    email: Optional[str]
    time_zone: Optional[str]
    time_zone_source: Optional[str]
    import_issues: list[str]


class ClientRules(BaseModel):
    client_id: str
    display_name: str
    references_required: int
    require_supervisor: bool
    max_years_since_worked_together: Optional[int]
    candidate_channels: list[str]
    reference_channels: list[str]
    call_window: str
    ats_type: str


class Span(BaseModel):
    state: str
    seconds: int
    open: bool


class Stage(BaseModel):
    state: str
    status: Literal["done", "current", "upcoming"]
    seconds: int


class EventRow(BaseModel):
    id: int
    type: str
    payload: dict
    created_at: datetime


class IdentityField(BaseModel):
    value: Optional[str]
    status: str
    spelled: Optional[str] = None
    source: Optional[str] = None


class Identity(BaseModel):
    reference_name: IdentityField
    organization: IdentityField


class CallInfo(BaseModel):
    outcome: str
    ended_reason: Optional[str]
    override: Optional[str]
    attempts: int
    started_at: str
    started_at_utc: datetime
    next_retry: Optional[str]
    next_retry_utc: Optional[datetime]


class Rule(BaseModel):
    id: str
    label: str
    possible: int
    earned: int
    status: Literal["earned", "missed", "not_applicable", "penalty"]
    note: Optional[str]


class Assessment(BaseModel):
    source_score: int
    source_achievable: int
    source_percent: int
    source_level: str
    source_reasons: list[str]
    breakdown: list[Rule]
    candidate_signal: str
    signal_reasons: list[str]


class RingLink(BaseModel):
    check_id: Optional[str]
    candidate_id: str
    candidate_name: str
    matched: str
    used_as: str


class TranscriptLine(BaseModel):
    t_seconds: float
    speaker: str
    text: str


class ReferenceDetail(BaseModel):
    ref_id: str
    name: str
    relationship: Optional[str]
    is_supervisor: bool
    reference_title: Optional[str]
    organization: Optional[str]
    unit: Optional[str]
    claimed_title: Optional[str]
    claimed_from: Optional[str]
    claimed_to: Optional[str]
    phone: Optional[str]
    email: Optional[str]
    status: str
    time_zone: str
    identity: Optional[Identity]
    last_call: Optional[CallInfo]
    transcript: list[TranscriptLine]
    assessment: Optional[Assessment]
    ring: list[RingLink]
    can_reply: bool
    can_interview: bool
    can_call: bool
    can_call_again: bool


class Finding(BaseModel):
    ref_id: Optional[str]
    ref_name: Optional[str]
    claim: str
    quote: str
    t_seconds: float
    sentiment: str
    verify: list[str]


class PositiveEvidence(BaseModel):
    """A verified quote behind a good result: an example the reference told, or their yes to rehire."""

    ref_id: str
    ref_name: str
    kind: Literal["example", "rehire"]
    quote: str
    t_seconds: float


class Redaction(BaseModel):
    ref_id: Optional[str]
    category: str
    t_seconds: float


class UnconfirmedName(BaseModel):
    ref_id: str
    field: Literal["reference_name", "organization", "mentioned_name"]
    value: Optional[str]
    spelled: Optional[str] = None
    status: Literal["unconfirmed", "mismatch"] = "unconfirmed"


class MessageRow(BaseModel):
    id: int
    direction: str
    channel: str
    party: str
    party_label: str
    body: str
    address_sent_to: Optional[str]
    intended_address: Optional[str]
    status: str
    created_at: datetime


class AtsUpdate(BaseModel):
    id: int
    event: str
    delivered: bool
    attempts: int
    last_error: Optional[str]
    payload: dict
    created_at: datetime


class CheckSummary(BaseModel):
    check_id: str
    state: str
    state_reason: Optional[str]
    flags: list[str]
    source_confidence: Optional[str]
    candidate_signal: Optional[str]
    overall_recommendation: Optional[str]
    narrative: Optional[str]
    reasons: list[str]
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime]
    terminal: bool


class CheckDetail(BaseModel):
    check: CheckSummary
    candidate: CandidateInfo
    client: ClientRules
    window_open: bool
    zone_name: str
    sample_reply: str
    stages: list[Stage]
    spans: list[Span]
    events: list[EventRow]
    references: list[ReferenceDetail]
    findings: list[Finding]
    positive_evidence: list[PositiveEvidence]
    redactions: list[Redaction]
    unconfirmed_names: list[UnconfirmedName]
    messages: list[MessageRow]
    ats_updates: list[AtsUpdate]


class ActiveCheck(BaseModel):
    check_id: str
    client_id: str
    state: str


class CandidateRow(CandidateInfo):
    issues: list[str]
    eligible_for: list[str]
    checks: list[ActiveCheck]


class ClientSummary(ClientConfig):
    active_checks: int
    total_checks: int


class ActionResult(BaseModel):
    ok: bool = True
    message: str
    check_id: Optional[str] = None
    vapi_call_id: Optional[str] = None


class StartCheck(BaseModel):
    client_id: str
    candidate_id: str


class CandidateReply(BaseModel):
    body: str = ""
    sample: bool = False


class ReferenceReply(BaseModel):
    body: str


class Interview(BaseModel):
    scenario: str = "strong"


# ---------- helpers ----------


def _full_name(candidate: Candidate | None, fallback: str = "") -> str:
    return f"{candidate.first_name} {candidate.last_name}".strip() if candidate else fallback


def _utc(moment: datetime | None) -> datetime | None:
    return as_utc(moment) if moment else None


def _candidate_info(candidate: Candidate) -> dict:
    return {
        "candidate_id": candidate.candidate_id,
        "first_name": candidate.first_name,
        "last_name": candidate.last_name,
        "full_name": _full_name(candidate),
        "role": candidate.role,
        "hiring_stage": candidate.hiring_stage,
        "phone": candidate.phone,
        "email": candidate.email,
        "time_zone": candidate.time_zone,
        "time_zone_source": candidate.time_zone_source,
        "import_issues": list(candidate.import_issues or []),
    }


def _window_text(config: ClientConfig) -> str:
    window = config.call_window
    return f"{window.start_hour}:00–{window.end_hour}:00" + (", weekdays" if window.weekdays_only else ", every day")


def _client_rules(config: ClientConfig) -> ClientRules:
    return ClientRules(
        client_id=config.client_id,
        display_name=config.display_name,
        references_required=config.references_required,
        require_supervisor=config.require_supervisor,
        max_years_since_worked_together=config.max_years_since_worked_together,
        candidate_channels=config.candidate_channels,
        reference_channels=config.reference_channels,
        call_window=_window_text(config),
        ats_type=config.ats.type,
    )


def _client_name(client_id: str) -> str:
    try:
        return load_client(client_id).display_name
    except FileNotFoundError:
        return client_id


def _stages(state: str, spans: list[dict]) -> list[Stage]:
    seconds: dict[str, int] = {}
    for span in spans:
        seconds[span["state"]] = seconds.get(span["state"], 0) + span["seconds"]
    visited = set(seconds)
    current = PIPELINE.index(state) if state in PIPELINE else -1
    stages = []
    for index, stage in enumerate(PIPELINE):
        if stage == state:
            status = "current" if state not in TERMINAL else "done"
        elif index < current or (current == -1 and stage in visited):
            status = "done"
        else:
            status = "upcoming"
        stages.append(Stage(state=stage, status=status, seconds=seconds.get(stage, 0)))
    return stages


def _latest(rows: list):
    return max(rows, key=lambda row: row.id or 0) if rows else None


def _assessment(row: ReferenceAssessment) -> Assessment:
    return Assessment(
        source_score=row.source_score,
        source_achievable=row.source_achievable or 100,
        source_percent=percent_of_achievable(row.source_score, row.source_achievable),
        source_level=row.source_level,
        source_reasons=list(row.source_reasons or []),
        breakdown=[Rule(**item) for item in score_breakdown(row.source_reasons or [])],
        candidate_signal=row.candidate_signal,
        signal_reasons=list(row.signal_reasons or []),
    )


def _identity(raw: dict | None) -> Identity | None:
    if not raw:
        return None
    return Identity(
        reference_name=IdentityField(**{key: raw["reference_name"].get(key) for key in ("value", "status", "spelled", "source")}),
        organization=IdentityField(**{key: raw["organization"].get(key) for key in ("value", "status", "spelled", "source")}),
    )


def _not_found(what: str) -> HTTPException:
    return HTTPException(404, f"No {what} with that id")


def _simulated_only() -> None:
    if messaging_mode() == "live":
        raise HTTPException(409, "Simulated replies are only available when MESSAGING_MODE=simulated")


# ---------- read endpoints ----------


@router.get("/meta", response_model=Meta)
def meta() -> Meta:
    return Meta(
        mode="live" if messaging_mode() == "live" else "simulated",
        test_phone=test_phone(),
        mock_ats_url=os.getenv("MOCK_ATS_URL") or "http://127.0.0.1:8001",
        desk_url=os.getenv("DESK_URL") or "http://127.0.0.1:8000",
        pipeline=PIPELINE,
        scenarios=[{"value": value, "label": label} for value, label in SCENARIOS],
    )


@router.get("/overview", response_model=Overview)
def overview() -> Overview:
    with get_session() as session:
        rows = _checks(session)
        checks = [row["check"] for row in rows]
        by_state: dict[str, int] = {}
        for check in checks:
            by_state[check.state] = by_state.get(check.state, 0) + 1
        today = as_utc(now()).date()
        clear = [check for check in checks if check.overall_recommendation == "clear"]
        review = [check for check in checks if check.overall_recommendation == "review"]
        durations = [
            int((as_utc(check.completed_at) - as_utc(check.created_at)).total_seconds())
            for check in clear
            if check.completed_at
        ]
        decided = len(clear) + len(review)
        averages = average_seconds([row["spans"] for row in rows])
        return Overview(
            total_checks=len(checks),
            active_checks=sum(1 for check in checks if check.state not in TERMINAL),
            completed_today=sum(1 for check in checks if check.completed_at and as_utc(check.completed_at).date() == today),
            checks_by_state=by_state,
            clear_count=len(clear),
            review_count=len(review),
            review_percent=round(len(review) * 100 / decided) if decided else None,
            avg_time_to_clear_seconds=int(sum(durations) / len(durations)) if durations else None,
            confidence_distribution={level: sum(1 for c in checks if c.source_confidence == level) for level in ("high", "medium", "low")},
            signal_distribution={level: sum(1 for c in checks if c.candidate_signal == level) for level in ("positive", "mixed", "concerning")},
            time_in_stage=[StageAverage(state=state, seconds=averages[state]) for state in [*PIPELINE, "needs_review"] if state in averages],
            needs_attention=[
                StuckCheck(
                    check_id=row["check"].check_id,
                    candidate_name=_full_name(row["candidate"], row["check"].candidate_id),
                    client_id=row["check"].client_id,
                    state=row["check"].state,
                    state_reason=row["check"].state_reason,
                    age_seconds=row["age"],
                )
                for row in rows
                if row["stuck"]
            ],
        )


@router.get("/checks", response_model=list[CheckRow])
def checks(
    state: Optional[str] = Query(None),
    client: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
) -> list[CheckRow]:
    needle = (q or "").strip().lower()
    names: dict[str, str] = {}
    with get_session() as session:
        result = []
        for row in _checks(session):
            check, candidate = row["check"], row["candidate"]
            if state and check.state != state:
                continue
            if client and check.client_id != client:
                continue
            name = _full_name(candidate, check.candidate_id)
            if needle and needle not in " ".join([name, check.check_id, check.candidate_id]).lower():
                continue
            if check.client_id not in names:
                names[check.client_id] = _client_name(check.client_id)
            result.append(
                CheckRow(
                    check_id=check.check_id,
                    candidate_id=check.candidate_id,
                    candidate_name=name,
                    role=candidate.role if candidate else "",
                    client_id=check.client_id,
                    client_name=names[check.client_id],
                    state=check.state,
                    state_reason=check.state_reason,
                    source_confidence=check.source_confidence,
                    candidate_signal=check.candidate_signal,
                    overall_recommendation=check.overall_recommendation,
                    flags=list(check.flags or []),
                    stuck=row["stuck"],
                    age_seconds=row["age"],
                    created_at=as_utc(check.created_at),
                    updated_at=as_utc(check.updated_at),
                )
            )
        return result


@router.get("/checks/{check_id}", response_model=CheckDetail)
def check_detail(check_id: str) -> CheckDetail:
    with get_session() as session:
        check = session.get(Check, check_id)
        if check is None:
            raise _not_found("check")
        candidate = session.get(Candidate, check.candidate_id)
        config = load_client(check.client_id)
        refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
        events = sorted(session.exec(select(Event).where(Event.check_id == check_id)).all(), key=lambda e: (e.created_at, e.id or 0))
        messages = sorted(session.exec(select(Message).where(Message.check_id == check_id)).all(), key=lambda m: (m.created_at, m.id or 0))
        outbox = session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check_id)).all()
        terminal = check.state in TERMINAL
        live = messaging_mode() == "live"
        spans = stage_spans(list(events), now())

        references: list[ReferenceDetail] = []
        assessed: dict[str, ReferenceAssessment] = {}
        unconfirmed: list[UnconfirmedName] = []
        positive: list[PositiveEvidence] = []
        for ref in refs:
            attempts = list(session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id)).all())
            tz_name = effective_zone(candidate, ref)
            call = _call_summary(ref, attempts, tz_name)
            latest = _latest(session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == ref.ref_id)).all())
            if latest:
                assessed[ref.ref_id] = latest
            identity = _identity(call["identity"] if call else None)
            if identity:
                for field in ("reference_name", "organization"):
                    item = getattr(identity, field)
                    if item.status != "confirmed":
                        status = "mismatch" if item.status == "mismatch" else "unconfirmed"
                        unconfirmed.append(UnconfirmedName(ref_id=ref.ref_id, field=field, value=item.value, spelled=item.spelled, status=status))
            last = _latest(attempts)
            for name in ((last.structured_answers or {}).get("unconfirmed_names") or []) if last else []:
                unconfirmed.append(UnconfirmedName(ref_id=ref.ref_id, field="mentioned_name", value=name))
            scored = _latest([attempt for attempt in attempts if attempt.status == "completed"]) if ref.status == "completed" else None
            for item in ((scored.structured_answers or {}).get("evidence") or []) if scored else []:
                positive.append(PositiveEvidence(ref_id=ref.ref_id, ref_name=ref.name, kind=item["kind"], quote=item["quote"], t_seconds=float(item["t_seconds"])))
            references.append(
                ReferenceDetail(
                    ref_id=ref.ref_id,
                    name=ref.name,
                    relationship=ref.relationship,
                    is_supervisor=ref.is_supervisor,
                    reference_title=ref.reference_title,
                    organization=ref.organization,
                    unit=ref.unit,
                    claimed_title=ref.claimed_title,
                    claimed_from=ref.claimed_from,
                    claimed_to=ref.claimed_to,
                    phone=ref.phone,
                    email=ref.email,
                    status=ref.status,
                    time_zone=tz_name,
                    identity=identity,
                    last_call=CallInfo(**{key: call[key] for key in CallInfo.model_fields}) if call else None,
                    transcript=[TranscriptLine(**line) for line in (call or {}).get("transcript") or []],
                    assessment=_assessment(latest) if latest else None,
                    ring=[
                        RingLink(check_id=item["check_id"], candidate_id=item["candidate_id"], candidate_name=item["candidate_name"], matched=item["matched"], used_as=item["as"])
                        for item in contact_matches(session, ref, check.candidate_id)
                    ],
                    can_reply=not terminal and ref.status in {"contacted", "scheduled"},
                    can_interview=ref.status in {"scheduled", "calling"} and check.state in {"scheduled", "interviewing"},
                    can_call=live and not terminal and ref.status in {"scheduled", "contacted", "collected"},
                    can_call_again=not terminal and ref.status in RECALLABLE,
                )
            )

        names = {ref.ref_id: ref.name for ref in refs}
        unconfirmed_refs = {item.ref_id for item in unconfirmed if item.field == "reference_name" and item.status == "unconfirmed"}
        mismatched_refs = {item.ref_id for item in unconfirmed if item.field == "reference_name" and item.status == "mismatch"}
        if check.report:
            raw_findings = list(check.report.get("findings") or [])
            raw_redactions = list(check.report.get("redactions") or [])
        else:
            raw_findings = [item for row in assessed.values() for item in (row.findings or [])]
            raw_redactions = [item for row in assessed.values() for item in (row.redactions or [])]
        findings = []
        for item in raw_findings:
            verify = []
            if item.get("claim") in VERIFY_CLAIMS:
                verify.append("the reference's recall disagrees with the candidate's claim")
            if item.get("ref_id") in unconfirmed_refs:
                verify.append("the reference's name was not confirmed by spelling")
            if item.get("ref_id") in mismatched_refs:
                verify.append("the reference's spelled name does not match the candidate's listing")
            findings.append(
                Finding(
                    ref_id=item.get("ref_id"),
                    ref_name=item.get("ref_name") or names.get(item.get("ref_id") or ""),
                    claim=item.get("claim") or "",
                    quote=item.get("quote") or "",
                    t_seconds=float(item.get("t_seconds") or 0),
                    sentiment=item.get("sentiment") or "neutral",
                    verify=verify,
                )
            )
        # Only the category and timestamp are ever stored for a redaction; nothing else is passed on.
        redactions = [Redaction(ref_id=item.get("ref_id"), category=item["category"], t_seconds=float(item["t_seconds"])) for item in raw_redactions]

        return CheckDetail(
            check=CheckSummary(
                check_id=check.check_id,
                state=check.state,
                state_reason=check.state_reason,
                flags=list(check.flags or []),
                source_confidence=check.source_confidence,
                candidate_signal=check.candidate_signal,
                overall_recommendation=check.overall_recommendation,
                narrative=(check.report or {}).get("narrative"),
                reasons=list((check.report or {}).get("reasons") or []),
                created_at=as_utc(check.created_at),
                updated_at=as_utc(check.updated_at),
                completed_at=_utc(check.completed_at),
                terminal=terminal,
            ),
            candidate=CandidateInfo(**_candidate_info(candidate)),
            client=_client_rules(config),
            window_open=within_window(now(), effective_zone(candidate), config.call_window),
            zone_name=effective_zone(candidate),
            sample_reply=sample_reply(config, check.candidate_id),
            stages=_stages(check.state, spans),
            spans=[Span(**span) for span in spans],
            events=[EventRow(id=event.id or 0, type=event.type, payload=event.payload or {}, created_at=as_utc(event.created_at)) for event in events],
            references=references,
            findings=findings,
            positive_evidence=positive,
            redactions=redactions,
            unconfirmed_names=unconfirmed,
            messages=[
                MessageRow(
                    id=message.id or 0,
                    direction=message.direction,
                    channel=message.channel,
                    party=message.party,
                    party_label="Candidate" if message.party == "candidate" else names.get(message.party, "Reference"),
                    body=message.body,
                    address_sent_to=message.address_sent_to,
                    intended_address=message.intended_address,
                    status=message.status,
                    created_at=as_utc(message.created_at),
                )
                for message in messages
            ],
            ats_updates=[
                AtsUpdate(id=row.id or 0, event=row.event, delivered=row.delivered, attempts=row.attempts, last_error=row.last_error, payload=row.payload or {}, created_at=as_utc(row.created_at))
                for row in sorted(outbox, key=lambda row: row.id or 0)
            ],
        )


@router.get("/clients", response_model=list[ClientSummary])
def clients() -> list[ClientSummary]:
    with get_session() as session:
        all_checks = session.exec(select(Check)).all()
        return [
            ClientSummary(
                **config.model_dump(),
                active_checks=sum(1 for c in all_checks if c.client_id == config.client_id and c.state not in TERMINAL),
                total_checks=sum(1 for c in all_checks if c.client_id == config.client_id),
            )
            for config in list_clients()
        ]


@router.get("/candidates", response_model=list[CandidateRow])
def candidates() -> list[CandidateRow]:
    configs = list_clients()
    with get_session() as session:
        people = sorted(session.exec(select(Candidate)).all(), key=lambda c: c.candidate_id)
        all_checks = session.exec(select(Check)).all()
        name_counts: dict[str, int] = {}
        for person in people:
            key = _full_name(person).lower()
            name_counts[key] = name_counts.get(key, 0) + 1
        rows = []
        for person in people:
            eligible = [config.client_id for config in configs if person.hiring_stage in config.eligible_stages]
            issues = list(person.import_issues or [])
            if name_counts[_full_name(person).lower()] > 1:
                issues.append("duplicate_name")
            if not eligible:
                issues.append("ineligible_stage")
            rows.append(
                CandidateRow(
                    **_candidate_info(person),
                    issues=issues,
                    eligible_for=eligible,
                    checks=[
                        ActiveCheck(check_id=c.check_id, client_id=c.client_id, state=c.state)
                        for c in sorted(all_checks, key=lambda c: c.created_at)
                        if c.candidate_id == person.candidate_id
                    ],
                )
            )
        return rows


# ---------- actions ----------


@router.post("/checks", response_model=ActionResult, status_code=201)
def create_check(body: StartCheck) -> ActionResult:
    try:
        load_client(body.client_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    with get_session() as session:
        try:
            check = start_check(session, body.client_id, body.candidate_id)
        except LookupError as exc:
            raise HTTPException(404, f"No candidate {body.candidate_id}; import the workbook first") from exc
        except IneligibleCandidate as exc:
            raise HTTPException(409, f"No check started: {exc}") from exc
        except DuplicateActiveCheck as exc:
            raise HTTPException(409, f"No check started: {exc}") from exc
        return ActionResult(message=f"Started {check.check_id} ({check.state.replace('_', ' ')})", check_id=check.check_id)


@router.post("/clients/{client_id}/import", response_model=ActionResult)
def import_client(client_id: str) -> ActionResult:
    try:
        load_client(client_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    with get_session() as session:
        if messaging_mode() == "live":
            # Every message would land on TEST_PHONE, so live mode starts one check at a time.
            summary = import_workbook(session, client_id, only=set())
            return ActionResult(message=f"Live mode: {summary['candidates']} candidates loaded, no checks started")
        summary = import_workbook(session, client_id)
    return ActionResult(
        message=f"{summary['checks_started']} checks started, {summary['skipped_stage']} skipped for stage, {summary['needs_review']} need a person"
    )


@router.post("/checks/{check_id}/cancel", response_model=ActionResult)
def cancel(check_id: str) -> ActionResult:
    with get_session() as session:
        check = session.get(Check, check_id)
        if check is None:
            raise _not_found("check")
        if check.state in TERMINAL:
            raise HTTPException(409, f"Not cancelled: the check is already {check.state.replace('_', ' ')}")
        cancel_check(session, check_id)
    return ActionResult(message="Check cancelled", check_id=check_id)


@router.post("/checks/{check_id}/rescore", response_model=ActionResult)
def rescore(check_id: str) -> ActionResult:
    """Re-run extraction and scoring from the stored transcripts; no call is placed and no SMS is sent."""
    with get_session() as session:
        if session.get(Check, check_id) is None:
            raise _not_found("check")
        try:
            after = rescore_check(session, check_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    result = (after["result"] or "").upper()
    return ActionResult(message=f"Re-scored from the transcripts: {after['source']} source, {after['signal']} signal, {result}", check_id=check_id)


@router.post("/references/{ref_id}/call", response_model=ActionResult)
def live_call(ref_id: str) -> ActionResult:
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise _not_found("reference")
        check_id = ref.check_id
        if messaging_mode() != "live":
            raise HTTPException(409, "No call placed: live calls need MESSAGING_MODE=live")
        check = session.get(Check, check_id)
        if check is None or check.state in TERMINAL:
            raise HTTPException(409, f"No call placed: the check is {check.state.replace('_', ' ') if check else 'missing'}")
        # An operator override: skips the call window and the scheduled time.
        attempt = start_call(session, ref_id, force=True)
        if attempt is None:
            check = session.get(Check, check_id)
            raise HTTPException(409, f"No call placed: the check is {check.state.replace('_', ' ') if check else 'missing'}")
        if attempt.status == "failed":
            raise HTTPException(502, f"Vapi call failed: {attempt.ended_reason}")
        return ActionResult(message=f"Calling TEST_PHONE now (Vapi call {attempt.vapi_call_id})", check_id=check_id, vapi_call_id=attempt.vapi_call_id)


@router.post("/references/{ref_id}/call-again", response_model=ActionResult)
def call_reference_again(ref_id: str) -> ActionResult:
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise _not_found("reference")
        name, check_id = ref.name, ref.check_id
        try:
            attempt = call_again(session, ref_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return ActionResult(message=call_again_notice(name, attempt), check_id=check_id, vapi_call_id=attempt.vapi_call_id if attempt else None)


@router.post("/checks/{check_id}/reply", response_model=ActionResult)
def candidate_reply(check_id: str, body: CandidateReply) -> ActionResult:
    _simulated_only()
    with get_session() as session:
        check = session.get(Check, check_id)
        if check is None:
            raise _not_found("check")
        if check.state != "awaiting_references":
            raise HTTPException(409, f"Reply not recorded: the check is {check.state.replace('_', ' ')}, not awaiting references")
        text = sample_reply(load_client(check.client_id), check.candidate_id) if body.sample else body.body
        if not text.strip():
            raise HTTPException(422, "Reply not recorded: the reply is empty")
        handle_candidate_message(session, check_id, text, test_phone())
    return ActionResult(message="Candidate reply recorded", check_id=check_id)


@router.post("/references/{ref_id}/reply", response_model=ActionResult)
def reference_reply(ref_id: str, body: ReferenceReply) -> ActionResult:
    _simulated_only()
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise _not_found("reference")
        if not body.body.strip():
            raise HTTPException(422, "Reply not recorded: the reply is empty")
        refused = reply_refused(ref, session.get(Check, ref.check_id))
        if refused:
            raise HTTPException(409, f"Reply not applied: {refused}")
        handle_reference_message(session, ref_id, body.body, test_phone())
        return ActionResult(message="Reference reply recorded", check_id=ref.check_id)


@router.post("/references/{ref_id}/interview", response_model=ActionResult)
def interview(ref_id: str, body: Interview) -> ActionResult:
    _simulated_only()
    if body.scenario not in {value for value, _ in SCENARIOS}:
        raise HTTPException(422, f"Unknown scenario {body.scenario}")
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise _not_found("reference")
        check = session.get(Check, ref.check_id)
        if ref.status not in {"scheduled", "calling"} or check is None or check.state not in {"scheduled", "interviewing"}:
            raise HTTPException(409, f"No interview recorded: the reference is {ref.status} and the check is {check.state.replace('_', ' ') if check else 'missing'}")
        record_simulated_outcome(session, ref_id, body.scenario)
        return ActionResult(message="Interview recorded", check_id=ref.check_id)
