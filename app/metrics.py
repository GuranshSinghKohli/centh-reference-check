"""Time in stage, from the state_changed audit trail."""

from __future__ import annotations

from datetime import datetime

from app.models import Event
from app.states import TERMINAL


def stage_spans(events: list[Event], moment: datetime) -> list[dict]:
    changes = sorted(
        (event for event in events if event.type == "state_changed"),
        key=lambda event: (event.created_at, event.id or 0),
    )
    spans = []
    for index, event in enumerate(changes):
        state = (event.payload or {}).get("to")
        if not state:
            continue
        start = event.created_at
        last = index + 1 == len(changes)
        # A finished check is not still spending time in its final state.
        end = start if last and state in TERMINAL else moment if last else changes[index + 1].created_at
        spans.append(
            {
                "state": state,
                "seconds": max(0, int((end - start).total_seconds())),
                "open": index + 1 == len(changes) and state not in TERMINAL,
            }
        )
    return spans


def current_stage_seconds(events: list[Event], moment: datetime) -> int:
    spans = stage_spans(events, moment)
    if not spans:
        return 0
    return spans[-1]["seconds"]


def average_seconds(spans_by_check: list[list[dict]]) -> dict[str, int]:
    totals: dict[str, list[int]] = {}
    for spans in spans_by_check:
        for span in spans:
            totals.setdefault(span["state"], []).append(span["seconds"])
    return {state: int(sum(values) / len(values)) for state, values in totals.items()}
