"""UTC clock with an optional frozen time for tests and demos."""

from __future__ import annotations

import os
from datetime import datetime, timezone


def now() -> datetime:
    raw = os.getenv("REFCHECK_NOW")
    if raw:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
