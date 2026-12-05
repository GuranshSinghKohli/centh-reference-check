"""Every state change goes through transition() and writes an Event."""

from __future__ import annotations

from sqlmodel import Session

from app.clock import now
from app.models import Check, Event

ALLOWED: dict[str, set[str]] = {
    "awaiting_references": {"contacting_references", "needs_review", "failed", "cancelled"},
    "contacting_references": {
        "scheduled",
        "awaiting_references",
        "needs_review",
        "failed",
        "cancelled",
    },
    "scheduled": {"interviewing", "contacting_references", "needs_review", "failed", "cancelled"},
    "interviewing": {"reporting", "scheduled", "needs_review", "failed", "cancelled"},
    "reporting": {"completed", "needs_review", "failed"},
    "needs_review": {
        "awaiting_references",
        "contacting_references",
        "scheduled",
        "interviewing",
        "reporting",
        "cancelled",
        "failed",
    },
    "failed": set(),
    "cancelled": set(),
    "completed": set(),
}

TERMINAL = {"completed", "failed", "cancelled"}


class InvalidTransition(Exception):
    def __init__(self, src: str, dst: str):
        self.src = src
        self.dst = dst
        super().__init__(f"Cannot move a check from {src} to {dst}")


def record_event(session: Session, check_id: str, event_type: str, payload: dict | None = None) -> Event:
    event = Event(check_id=check_id, type=event_type, payload=payload or {}, created_at=now())
    session.add(event)
    return event


def open_check(session: Session, check: Check) -> None:
    """Record the initial state. Later changes must use transition()."""
    check.created_at = check.created_at or now()
    check.updated_at = now()
    session.add(check)
    record_event(
        session,
        check.check_id,
        "state_changed",
        {"from": None, "to": check.state, "reason": check.state_reason},
    )


def transition(session: Session, check: Check, new_state: str, reason: str | None = None) -> None:
    if new_state == check.state:
        return
    allowed = ALLOWED.get(check.state, set())
    if new_state not in allowed:
        raise InvalidTransition(check.state, new_state)
    previous = check.state
    moment = now()
    check.state = new_state
    check.state_reason = reason
    check.updated_at = moment
    if new_state == "completed":
        check.completed_at = moment
    session.add(check)
    record_event(
        session,
        check.check_id,
        "state_changed",
        {"from": previous, "to": new_state, "reason": reason},
    )
