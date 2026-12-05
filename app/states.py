"""Check lifecycle. Every state change goes through transition() so illegal jumps are impossible
and every change is written to the event log (that log is the audit trail for the demo)."""
from enum import Enum


class State(str, Enum):
    AWAITING_REFERENCES = "awaiting_references"      # asked candidate, waiting for a reply
    CONTACTING_REFERENCES = "contacting_references"  # reaching out to references to book calls
    SCHEDULED = "scheduled"                          # at least one call booked, waiting for others
    INTERVIEWING = "interviewing"                    # calls in progress
    REPORTING = "reporting"                          # all calls done, building the report
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"                    # stuck: a human on our team should look
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = {State.COMPLETED, State.FAILED, State.CANCELLED}

ALLOWED = {
    State.AWAITING_REFERENCES: {State.CONTACTING_REFERENCES, State.NEEDS_REVIEW, State.FAILED, State.CANCELLED},
    State.CONTACTING_REFERENCES: {State.SCHEDULED, State.NEEDS_REVIEW, State.FAILED, State.CANCELLED,
                                  State.AWAITING_REFERENCES},  # back, if a reference is unusable
    State.SCHEDULED: {State.INTERVIEWING, State.CONTACTING_REFERENCES, State.NEEDS_REVIEW, State.FAILED,
                      State.CANCELLED},
    State.INTERVIEWING: {State.REPORTING, State.SCHEDULED, State.CONTACTING_REFERENCES, State.NEEDS_REVIEW,
                         State.FAILED, State.CANCELLED},
    State.REPORTING: {State.COMPLETED, State.NEEDS_REVIEW, State.FAILED},
    State.NEEDS_REVIEW: {State.AWAITING_REFERENCES, State.CONTACTING_REFERENCES, State.SCHEDULED,
                         State.FAILED, State.CANCELLED},
    State.COMPLETED: set(),
    State.FAILED: set(),
    State.CANCELLED: set(),
}


class InvalidTransition(Exception):
    pass


def check_transition(current: str, new: State) -> None:
    cur = State(current)
    if new not in ALLOWED[cur]:
        raise InvalidTransition(f"Cannot go from {cur.value} to {new.value}")
