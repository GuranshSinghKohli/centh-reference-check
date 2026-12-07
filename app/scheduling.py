"""Call window and the small set of times people actually text back."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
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
_NOW = re.compile(r"\b(now|right now|ready|go ahead|anytime|any time|i'm free|im free|free now|call me)\b", re.I)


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
    parsed = _parse_clock_detail(text)
    return parsed[:2] if parsed else None


def _parse_clock_detail(text: str) -> tuple[int, int, bool] | None:
    """(hour, minute, assumed_pm). A bare 1-7 with no am/pm is read as the afternoon."""
    match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?![\d/])", text, re.I)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower().replace(".", "")
    assumed = False
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    if not meridiem and 1 <= hour < 8:
        hour += 12
        assumed = True
    if hour > 23 or minute > 59:
        return None
    return hour, minute, assumed


_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?![\d/])", re.I)
# Words before a time that make it the one wanted ("to 8:53pm", "make it 4") or the one being replaced ("from 3", "not 2pm").
_TARGET_BEFORE = re.compile(r"(?:\bto|\bmake it|\binstead(?! of))\s*(?:at\s*|around\s*)?$", re.I)
_TARGET_AFTER = re.compile(r"^\s*(?:instead|please)\b", re.I)
_OLD_BEFORE = re.compile(r"(?:\bfrom|\bnot|\binstead of|\bmy|\bthe)\s*(?:at\s*)?$", re.I)
_TIME_WORD_BEFORE = re.compile(r"(?:\bat|\bto|\bfrom|\bby|\baround|\babout|\bnot|\bmake it|\bmy|\bthe|\bor|\buntil|\btill)\s*$", re.I)


class AmbiguousTime(ValueError):
    """A reply with several times and nothing saying which one is wanted."""

    def __init__(self, guess: str):
        super().__init__(f"ambiguous time, maybe {guess}")
        self.guess = guess


def _pick_clock(text: str, current: tuple[int, int] | None = None) -> tuple[int, int, bool, str, bool] | None:
    """(hour, minute, assumed_pm, words, several) for the time the reply asks for; `several` when it named others.

    With several times, the wanted one follows "to", "make it" or comes with "instead"; one after "from" or "not",
    or one equal to the current booking, is the time being replaced."""
    matches = [match for match in _CLOCK.finditer(text) if _parse_clock_detail(match.group(0))]
    if not matches:
        return None
    if len(matches) > 1:
        timelike = [match for match in matches if match.group(2) or match.group(3) or _TIME_WORD_BEFORE.search(text[: match.start()])]
        matches = timelike or matches[:1]
    parsed = [(match, _parse_clock_detail(match.group(0))) for match in matches]
    if len(parsed) == 1:
        match, (hour, minute, assumed) = parsed[0]
        return hour, minute, assumed, match.group(0).strip(), False
    targets = [item for item in parsed if _TARGET_BEFORE.search(text[: item[0].start()]) or _TARGET_AFTER.search(text[item[0].end() :])]
    if len(targets) != 1:
        rest = [item for item in parsed if not _OLD_BEFORE.search(text[: item[0].start()]) and item[1][:2] != current]
        targets = rest if len(rest) == 1 else []
    if not targets:
        match, (hour, minute, _) = next((item for item in reversed(parsed) if item[1][:2] != current), parsed[-1])
        raise AmbiguousTime(_clock_words(hour, minute))
    match, (hour, minute, assumed) = targets[0]
    said = match.group(0).strip()
    if not re.search(r"[ap]\.?m", said, re.I):
        others = [other.group(0) for other, _ in parsed if other is not match]
        if hour < 12 and any(re.search(r"p\.?m", other, re.I) for other in others):
            hour, assumed = hour + 12, True
        elif assumed and any(re.search(r"a\.?m", other, re.I) for other in others):
            hour, assumed = hour - 12, False
    return hour, minute, assumed, said, True


def _clock_words(hour: int, minute: int) -> str:
    return f"{(hour % 12) or 12}:{minute:02d} {'PM' if hour >= 12 else 'AM'}"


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
    slot = interpret_reply(body, tz_name, window, moment)
    return slot.when, slot.reason


@dataclass
class Slot:
    when: datetime
    # call_me_now, requested, next_window (now, outside hours), moved_into_window (asked for outside hours), past
    reason: str
    # How a loose phrase was read, said back in the confirmation so nothing is guessed silently.
    note: str | None = None


_MONTHS = {name: index for index, name in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTH_DAY = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_RELATIVE = re.compile(r"\bin\s+(half an|an?|one|\d+(?:\.\d+)?)\s*(minutes?|mins?|m|hours?|hrs?|h)\b", re.I)
_NEXT_WEEK = re.compile(r"\bnext week\b|\b(?:can['’]?t|cannot|can not|not|busy)\b.*\bthis week\b", re.I)
_PAST_DAY = re.compile(r"\b(yesterday|last night)\b", re.I)
_DAY_WORD = re.compile(r"\b(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)


def _parts_of_day(window: CallWindow) -> list[tuple[re.Pattern, tuple[int, int]]]:
    return [
        (re.compile(r"\b(?:any ?time|whenever)\b", re.I), (window.start_hour, 0)),
        (re.compile(r"\bafter lunch\b|\blunch(?:time)?\b", re.I), (13, 0)),
        (re.compile(r"\bend of (?:the )?day\b|\beod\b|\blate afternoon\b", re.I), (max(window.end_hour - 1, window.start_hour), 0)),
        (re.compile(r"\bmorning\b", re.I), (10, 0)),
        (re.compile(r"\bafternoon\b", re.I), (14, 0)),
        (re.compile(r"\b(?:evening|tonight)\b", re.I), (18, 0)),
    ]


def _short(moment: datetime, tz: ZoneInfo) -> str:
    local = as_utc(moment).astimezone(tz)
    hour = local.strftime("%I").lstrip("0") or "12"
    return local.strftime(f"%a %b {local.day}, {hour}:%M %p")


def _soon(moment: datetime, tz_name: str | None, window: CallWindow) -> datetime:
    soon = moment + timedelta(minutes=1)
    if within_window(moment, tz_name, window) and within_window(soon, tz_name, window):
        return soon
    return next_window_open(moment, tz_name, window)


def interpret_reply(
    body: str, tz_name: str | None, window: CallWindow, moment: datetime | None = None, current: datetime | None = None
) -> Slot:
    """Read a reference's reply into a call time. Raises ValueError when the reply has no time in it, and
    AmbiguousTime when it has several and nothing says which one is wanted. `current` is the existing booking."""
    moment = as_utc(moment or now())
    tz = zone(tz_name)
    local_now = moment.astimezone(tz)
    text = body.strip()
    booked = as_utc(current).astimezone(tz) if current else None

    if relative := _RELATIVE.search(text):
        amount_text = relative.group(1).lower()
        amount = 0.5 if amount_text == "half an" else 1.0 if amount_text in {"a", "an", "one"} else float(amount_text)
        unit = relative.group(2).lower()
        delta = timedelta(minutes=amount) if unit.startswith("m") else timedelta(hours=amount)
        return _fit(moment + delta, tz_name, window, "requested", None, moment)

    if _PAST_DAY.search(text) and not _DAY_WORD.search(text):
        return Slot(_soon(moment, tz_name, window), "past")

    if _NEXT_WEEK.search(text):
        monday = local_now.date() + timedelta(days=7 - local_now.weekday())
        when = datetime(monday.year, monday.month, monday.day, window.start_hour, tzinfo=tz)
        return Slot(when.astimezone(timezone.utc), "requested", f'We read that as next week: {_short(when, tz)}, the start of our calling hours.')

    target_day = None
    day_named = False
    remainder = text
    if date_match := _MONTH_DAY.search(text):
        month = _MONTHS[date_match.group(1).lower()[:3]]
        day = int(date_match.group(2))
        try:
            target_day = local_now.date().replace(month=month, day=day)
        except ValueError:
            target_day = None
        if target_day is not None and target_day < local_now.date():
            target_day = target_day.replace(year=target_day.year + 1)
        remainder = text[: date_match.start()] + " " + text[date_match.end() :]
        day_named = target_day is not None

    picked = _pick_clock(remainder, (booked.hour, booked.minute) if booked else None)
    clock = picked[:3] if picked else None
    phrase = None
    if clock is None:
        for pattern, hour_minute in _parts_of_day(window):
            if found := pattern.search(remainder):
                phrase = found.group(0)
                clock = (*hour_minute, False)
                break

    if not day_named and re.search(r"\btomorrow\b", text, re.I):
        target_day = local_now.date() + timedelta(days=1)
        day_named = True
    elif not day_named:
        for name, index in _WEEKDAYS.items():
            if re.search(rf"\b{name}\b", text, re.I):
                hour, minute = clock[:2] if clock else (10, 0)
                delta = (index - local_now.weekday()) % 7
                if delta == 0 and (hour, minute) <= (local_now.hour, local_now.minute):
                    delta = 7
                target_day = local_now.date() + timedelta(days=delta)
                day_named = True
                break

    if clock is None and not day_named:
        if wants_now(text):
            soon = _soon(moment, tz_name, window)
            return Slot(soon, "call_me_now" if soon - moment <= timedelta(minutes=1) else "next_window")
        raise ValueError("no time found")

    hour, minute, assumed = clock or (10, 0, False)
    if clock is None:
        phrase = "no time given"
    # "change my 10am to 11:30" moves the booked call, so it stays on the booked day.
    moving = picked is not None and picked[4] and booked is not None and booked.date() >= local_now.date()
    day = target_day or (booked.date() if moving else local_now.date())
    when = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
    note = None
    if phrase == "no time given":
        note = f"No time was given, so we picked {_short(when, tz)}."
    elif phrase:
        quoted = text if re.match(r"any|whenever", phrase, re.I) else phrase
        note = f'We read "{quoted}" as {_short(when, tz)}.'
    elif assumed:
        said = re.search(r"\d{1,2}(?::\d{2})?", picked[3]).group(0)
        note = f'We read "{said}" as {when.strftime("%-I:%M %p")}.'
    if when.astimezone(timezone.utc) <= moment:
        if day_named:
            return Slot(_soon(moment, tz_name, window), "past", note)
        when = when + timedelta(days=1)
        return _fit(when.astimezone(timezone.utc), tz_name, window, "past", note, moment)
    return _fit(when.astimezone(timezone.utc), tz_name, window, "requested", note, moment)


def _fit(when: datetime, tz_name: str | None, window: CallWindow, reason: str, note: str | None, moment: datetime) -> Slot:
    if within_window(when, tz_name, window):
        return Slot(when, reason, note)
    return Slot(next_window_open(when, tz_name, window), "past" if reason == "past" else "moved_into_window", note)
