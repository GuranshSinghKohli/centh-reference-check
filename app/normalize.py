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


# Partial map of US area codes. Unknown codes leave the zone unknown rather than guessing.
_AREA_CODE_ZONES = {
    "America/New_York": [
        "201", "202", "203", "212", "215", "216", "267", "301", "302", "305", "347", "404",
        "407", "410", "412", "413", "434", "470", "508", "516", "571", "585", "603", "609",
        "610", "617", "631", "646", "678", "703", "718", "732", "757", "786", "804", "813",
        "860", "904", "908", "914", "917", "919", "954", "973", "980",
    ],
    "America/Chicago": [
        "205", "210", "214", "217", "224", "251", "262", "281", "309", "312", "314", "316",
        "414", "469", "479", "501", "504", "512", "601", "608", "612", "615", "630", "651",
        "713", "773", "816", "817", "832", "847", "901", "952", "972",
    ],
    "America/Denver": ["303", "385", "406", "505", "575", "719", "720", "801", "970"],
    "America/Phoenix": ["480", "520", "602", "623", "928"],
    "America/Los_Angeles": [
        "206", "209", "213", "253", "310", "323", "360", "408", "415", "425", "503", "510",
        "530", "541", "559", "619", "626", "650", "661", "702", "707", "714", "725", "760",
        "805", "818", "858", "909", "916", "925", "949", "971",
    ],
    "America/Anchorage": ["907"],
    "Pacific/Honolulu": ["808"],
}
AREA_CODE_ZONES = {code: zone for zone, codes in _AREA_CODE_ZONES.items() for code in codes}

ZONE_LABELS = {
    "America/New_York": "Eastern",
    "America/Chicago": "Central",
    "America/Denver": "Mountain",
    "America/Phoenix": "Arizona",
    "America/Los_Angeles": "Pacific",
    "America/Anchorage": "Alaska",
    "Pacific/Honolulu": "Hawaii",
}

_ZONE_WORDS = {
    "eastern": "America/New_York",
    "central": "America/Chicago",
    "mountain": "America/Denver",
    "arizona": "America/Phoenix",
    "pacific": "America/Los_Angeles",
    "alaska": "America/Anchorage",
    "hawaii": "Pacific/Honolulu",
}
_ZONE_ABBREVIATIONS = {
    "est": "America/New_York",
    "edt": "America/New_York",
    "cst": "America/Chicago",
    "cdt": "America/Chicago",
    "mst": "America/Denver",
    "mdt": "America/Denver",
    "pst": "America/Los_Angeles",
    "pdt": "America/Los_Angeles",
    "akst": "America/Anchorage",
    "hst": "Pacific/Honolulu",
}
# Bare "central" or "pacific" also appear in employer names, so a zone word needs "time" after it.
_ZONE_WORD_PATTERN = re.compile(
    r"\b(" + "|".join(_ZONE_WORDS) + r")\s+(?:standard\s+|daylight\s+)?time\b", re.I
)
_ZONE_ABBREVIATION_PATTERN = re.compile(r"\b(" + "|".join(_ZONE_ABBREVIATIONS) + r")\b", re.I)
_IANA_PATTERN = re.compile(r"\b(America/[A-Za-z_]+|Pacific/Honolulu)\b")


def zone_from_area_code(phone: str | None) -> str | None:
    normalized = normalize_phone(phone)
    if not normalized or not normalized.startswith("+1") or len(normalized) != 12:
        return None
    return AREA_CODE_ZONES.get(normalized[2:5])


def parse_time_zone(text: str | None) -> str | None:
    if not text:
        return None
    iana = _IANA_PATTERN.search(text)
    if iana:
        return iana.group(1)
    word = _ZONE_WORD_PATTERN.search(text)
    if word:
        return _ZONE_WORDS[word.group(1).lower()]
    abbreviation = _ZONE_ABBREVIATION_PATTERN.search(text)
    if abbreviation:
        return _ZONE_ABBREVIATIONS[abbreviation.group(1).lower()]
    return None


def zone_label(zone_name: str | None) -> str:
    if not zone_name:
        return "unknown"
    return ZONE_LABELS.get(zone_name, zone_name)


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
    if not re.search(r"\d{4}", text):
        # The transcriber splits a spoken year: "June 20, 24" is June 2024.
        text = re.sub(r"\b(19|20)\s+(\d{2})\b", r"\1\2", text)
    iso = re.search(r"(\d{4})[-/](\d{1,2})", text)
    if iso:
        year, month = int(iso.group(1)), int(iso.group(2))
        if 1 <= month <= 12:
            return year, month
    named = re.search(r"([a-z]+)\s+(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(\d{4})", text)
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
