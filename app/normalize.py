"""Phone, email, date, and title comparisons. Scoring depends on these."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime

PERSONAL_EMAIL_DOMAINS = {
    "gmail.com",
    "yahoo.com",
    "hotmail.com",
    "outlook.com",
    "live.com",
    "icloud.com",
    "me.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "msn.com",
}

_TITLE_ALIASES = {
    "rn": "registered nurse",
    "r.n.": "registered nurse",
    "lpn": "licensed practical nurse",
    "lvn": "licensed vocational nurse",
    "cna": "certified nursing assistant",
    "ot": "occupational therapist",
    "pt": "physical therapist",
    "ma": "medical assistant",
    "np": "nurse practitioner",
}

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def normalize_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        digits = "1" + digits
    if len(digits) < 10:
        return None
    return f"+{digits}"


def normalize_email(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip().lower()
    return text or None


def email_domain(raw: str | None) -> str | None:
    email = normalize_email(raw)
    if not email or "@" not in email:
        return None
    return email.split("@", 1)[1]


def email_domain_matches_org(email: str | None, organization: str | None) -> bool | None:
    domain = email_domain(email)
    if domain is None:
        return None
    if domain in PERSONAL_EMAIL_DOMAINS:
        return False
    if not organization:
        return None
    host = domain.split(".")[0]
    tokens = [tok for tok in re.findall(r"[a-z0-9]+", organization.lower()) if len(tok) >= 4]
    if not tokens:
        return False
    return any(tok in host or host in tok for tok in tokens)


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def parse_year_month(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    text = value.strip().lower().replace(",", " ")
    iso = re.search(r"(\d{4})[-/](\d{1,2})", text)
    if iso:
        year, month = int(iso.group(1)), int(iso.group(2))
        if 1 <= month <= 12:
            return year, month
    named = re.search(r"([a-z]+)\s+(\d{4})", text)
    if named and named.group(1) in _MONTHS:
        return int(named.group(2)), _MONTHS[named.group(1)]
    year_only = re.fullmatch(r"\s*(\d{4})\s*", text)
    if year_only:
        return int(year_only.group(1)), 1
    return None


def parse_period_end(value: str | None) -> date | None:
    parsed = parse_year_month(value)
    if not parsed:
        return None
    year, month = parsed
    if re.fullmatch(r"\s*\d{4}\s*", value or ""):
        return date(year, 12, 31)
    return _month_end(year, month)


def parse_period_start(value: str | None) -> date | None:
    parsed = parse_year_month(value)
    if not parsed:
        return None
    year, month = parsed
    return date(year, month, 1)


def subtract_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def split_date_range(text: str) -> tuple[str | None, str | None]:
    match = re.search(
        r"((?:[A-Za-z]+\s+)?\d{4}(?:[-/]\d{1,2})?)\s*(?:to|through|until|-|–|—)\s*((?:[A-Za-z]+\s+)?\d{4}(?:[-/]\d{1,2})?)",
        text,
        flags=re.I,
    )
    if not match:
        return None, None
    return match.group(1).strip(), match.group(2).strip()


def dates_overlap(
    claimed_from: str | None,
    claimed_to: str | None,
    recalled_from: str | None,
    recalled_to: str | None,
    slack_years: int = 1,
) -> bool | None:
    """True when intervals overlap after expanding each side by slack_years.

    None means the reference did not recall a usable start or end.
    """
    c0 = parse_period_start(claimed_from)
    c1 = parse_period_end(claimed_to) or parse_period_end(claimed_from)
    r0 = parse_period_start(recalled_from)
    r1 = parse_period_end(recalled_to) or parse_period_end(recalled_from)
    if c0 is None or c1 is None:
        return False
    if r0 is None or r1 is None:
        return None
    if r1 < r0:
        r0, r1 = r1, r0
    c0s = subtract_years(c0, slack_years)
    c1s = date(c1.year + slack_years, c1.month, min(c1.day, 28))
    return r0 <= c1s and r1 >= c0s


def canonical_title(value: str | None) -> str | None:
    if not value:
        return None
    text = re.sub(r"[^a-z0-9.\s]", " ", value.lower())
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    return _TITLE_ALIASES.get(text, text)


def titles_match(claimed: str | None, recalled: str | None) -> bool | None:
    recalled_norm = canonical_title(recalled)
    claimed_norm = canonical_title(claimed)
    if recalled_norm is None:
        return None
    if claimed_norm is None:
        return False
    if claimed_norm == recalled_norm:
        return True
    return claimed_norm in recalled_norm or recalled_norm in claimed_norm


def years_within(claimed_to: str | None, today: date, max_years: int) -> bool:
    end = parse_period_end(claimed_to)
    if end is None:
        return False
    return end >= subtract_years(today, max_years)


def today_from(moment: datetime) -> date:
    return moment.date()
