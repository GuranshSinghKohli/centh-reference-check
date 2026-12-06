"""Tables for one check per candidate per client."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, TypeAdapter
from sqlalchemy import Column, JSON, event
from sqlmodel import Field, SQLModel

from app.clock import now


class TranscriptEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    t_seconds: float
    speaker: str
    text: str


_TRANSCRIPT = TypeAdapter(list[TranscriptEntry])


def validate_transcript(entries: list | None) -> list[dict] | None:
    """Raise pydantic.ValidationError unless every entry is {t_seconds, speaker, text}."""
    if entries is None:
        return None
    return [entry.model_dump() for entry in _TRANSCRIPT.validate_python(entries)]


class Candidate(SQLModel, table=True):
    __tablename__ = "candidates"

    candidate_id: str = Field(primary_key=True)
    first_name: str
    last_name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    role: str = ""
    hiring_stage: str = ""
    time_zone: Optional[str] = None
    time_zone_source: Optional[str] = None
    import_issues: list = Field(default_factory=list, sa_column=Column(JSON))


class Check(SQLModel, table=True):
    __tablename__ = "checks"

    check_id: str = Field(primary_key=True)
    candidate_id: str = Field(index=True)
    client_id: str = Field(index=True)
    state: str = "awaiting_references"
    state_reason: Optional[str] = None
    flags: list = Field(default_factory=list, sa_column=Column(JSON))
    collect_attempts: int = 0
    source_confidence: Optional[str] = None
    candidate_signal: Optional[str] = None
    overall_recommendation: Optional[str] = None
    report: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
    completed_at: Optional[datetime] = None


class Reference(SQLModel, table=True):
    __tablename__ = "references"

    ref_id: str = Field(primary_key=True)
    check_id: str = Field(index=True)
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    relationship: Optional[str] = None
    is_supervisor: bool = False
    organization: Optional[str] = None
    unit: Optional[str] = None
    reference_title: Optional[str] = None
    claimed_title: Optional[str] = None
    claimed_from: Optional[str] = None
    claimed_to: Optional[str] = None
    email_domain_matches_org: Optional[bool] = None
    time_zone: Optional[str] = None
    status: str = "collected"
    scheduled_at: Optional[datetime] = None
    contact_attempts: int = 0
    call_attempts: int = 0
    # "operator" after a manual call outside the window, so its no-answer retries may also ring outside it.
    window_override: Optional[str] = None


class Message(SQLModel, table=True):
    __tablename__ = "messages"

    id: Optional[int] = Field(default=None, primary_key=True)
    check_id: str = Field(index=True)
    party: str
    direction: str
    channel: str = "sms"
    address_sent_to: Optional[str] = None
    intended_address: Optional[str] = None
    body: str = ""
    status: str = "simulated"
    provider_id: Optional[str] = None
    created_at: datetime = Field(default_factory=now)


class CallAttempt(SQLModel, table=True):
    __tablename__ = "call_attempts"

    id: Optional[int] = Field(default=None, primary_key=True)
    ref_id: str = Field(index=True)
    vapi_call_id: Optional[str] = None
    status: str = "in_progress"
    started_at: datetime = Field(default_factory=now)
    ended_at: Optional[datetime] = None
    ended_reason: Optional[str] = None
    vapi_ended_reason: Optional[str] = None
    # Why this call rang outside the client's call window: "operator" or "demo". None when inside it.
    window_override: Optional[str] = None
    transcript: Optional[list] = Field(default=None, sa_column=Column(JSON))
    structured_answers: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    recalled_title: Optional[str] = None
    recalled_from: Optional[str] = None
    recalled_to: Optional[str] = None
    relationship_confirmed: Optional[bool] = None
    supervisor_confirmed: Optional[bool] = None


@event.listens_for(CallAttempt, "before_insert")
@event.listens_for(CallAttempt, "before_update")
def _check_transcript(mapper, connection, attempt: CallAttempt) -> None:
    attempt.transcript = validate_transcript(attempt.transcript)


class ReferenceAssessment(SQLModel, table=True):
    __tablename__ = "reference_assessments"

    id: Optional[int] = Field(default=None, primary_key=True)
    ref_id: str = Field(index=True)
    call_attempt_id: Optional[int] = None
    source_score: int = 0
    source_achievable: Optional[int] = None
    source_level: str = "low"
    source_reasons: list = Field(default_factory=list, sa_column=Column(JSON))
    candidate_signal: str = "mixed"
    signal_reasons: list = Field(default_factory=list, sa_column=Column(JSON))
    findings: list = Field(default_factory=list, sa_column=Column(JSON))
    redactions: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=now)


class Event(SQLModel, table=True):
    __tablename__ = "events"

    id: Optional[int] = Field(default=None, primary_key=True)
    check_id: str = Field(index=True)
    type: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=now)


class AtsOutbox(SQLModel, table=True):
    __tablename__ = "ats_outbox"

    id: Optional[int] = Field(default=None, primary_key=True)
    check_id: str = Field(index=True)
    client_id: str
    event: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    delivered: bool = False
    attempts: int = 0
    last_error: Optional[str] = None
    created_at: datetime = Field(default_factory=now)
