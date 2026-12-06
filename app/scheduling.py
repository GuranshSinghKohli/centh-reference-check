"""Call window and the small set of times people actually text back."""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.client_config import CallWindow
from app.clock import as_utc, now

_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_NOW = re.compile(r"\b(now|right now|anytime|any time|i'm free|im free|free now|call me)\b", re.I)


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "America/New_York")
    except Exception:
        return ZoneInfo("America/New_York")


def demo_ignores_call_window() -> bool:
    return os.getenv("DEMO_IGNORE_CALL_WINDOW") == "1"


def within_window(moment: datetime, tz_name: str | None, window: CallWindow) -> bool:
    return demo_ignores_call_window() or within_call_hours(moment, tz_name, window)


def within_call_hours(moment: datetime, tz_name: str | None, window: CallWindow) -> bool:
    """The client's real window, ignoring demo mode. Use this to record overrides."""
    local = as_utc(moment).astimezone(zone(tz_name))
    if window.weekdays_only and local.weekday() >= 5:
        return False
    return window.start_hour <= local.hour < window.end_hour


def next_window_open(moment: datetime, tz_name: str | None, window: CallWindow) -> datetime:
    local = as_utc(moment).astimezone(zone(tz_name))
    cursor = local
    for _ in range(10):
        if window.weekdays_only and cursor.weekday() >= 5:
            skip = 7 - cursor.weekday()
            cursor = (cursor + timedelta(days=skip)).replace(
                hour=window.start_hour, minute=0, second=0, microsecond=0
            )
            continue
        if cursor.hour < window.start_hour:
            cursor = cursor.replace(hour=window.start_hour, minute=0, second=0, microsecond=0)
            return cursor.astimezone(timezone.utc)
        if cursor.hour >= window.end_hour:
            cursor = (cursor + timedelta(days=1)).replace(
                hour=window.start_hour, minute=0, second=0, microsecond=0
            )
            continue
        return cursor.astimezone(timezone.utc)
    return cursor.astimezone(timezone.utc)


def _parse_clock(text: str) -> tuple[int, int] | None:
    match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", text, re.I)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    if not meridiem and hour < 8:
        hour += 12
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def wants_now(body: str) -> bool:
    return _NOW.search(body) is not None


def parse_requested_time(body: str, tz_name: str | None, moment: datetime | None = None) -> datetime | None:
    """Return a naive UTC datetime, or None if the text has no time in it."""
    moment = moment or now()
    local_now = as_utc(moment).astimezone(zone(tz_name))
    text = body.strip()

    iso = re.search(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2})(?::(\d{2}))?)?", text)
    if iso:
        hour = int(iso.group(4) or 9)
        minute = int(iso.group(5) or 0)
        local = datetime(
            int(iso.group(1)),
            int(iso.group(2)),
            int(iso.group(3)),
            hour,
            minute,
            tzinfo=zone(tz_name),
        )
        return local.astimezone(timezone.utc)

    clock = _parse_clock(text)
    if clock is None and not re.search(r"\b(tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, re.I):
        return None
    hour, minute = clock or (10, 0)
    target_day = local_now.date()
    if re.search(r"\btomorrow\b", text, re.I):
        target_day = local_now.date() + timedelta(days=1)
    else:
        for name, index in _WEEKDAYS.items():
            if re.search(rf"\b{name}\b", text, re.I):
                delta = (index - local_now.weekday()) % 7
                if delta == 0 and (hour, minute) <= (local_now.hour, local_now.minute):
                    delta = 7
                target_day = local_now.date() + timedelta(days=delta)
                break
    local = datetime(target_day.year, target_day.month, target_day.day, hour, minute, tzinfo=zone(tz_name))
    return local.astimezone(timezone.utc)


def slot_for_reply(
    body: str,
    tz_name: str | None,
    window: CallWindow,
    moment: datetime | None = None,
) -> tuple[datetime, str]:
    """Choose when to call. 'now' inside the window waits about a minute."""
    moment = moment or now()
    if wants_now(body):
        if within_window(moment, tz_name, window):
            soon = moment + timedelta(minutes=1)
            if within_window(soon, tz_name, window):
                return soon, "call_me_now"
        opened = next_window_open(moment, tz_name, window)
        return opened, "next_window"
    requested = parse_requested_time(body, tz_name, moment)
    if requested is None:
        raise ValueError("no time found")
    if within_window(requested, tz_name, window):
        return requested, "requested"
    opened = next_window_open(requested, tz_name, window)
    return opened, "moved_into_window"
