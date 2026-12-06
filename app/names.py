"""Keep report text to names we can stand behind: spelled on the call or in our records."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

# Capitalized words that are not people or employers.
COMMON = {
    "i", "ok", "okay", "ai", "mr", "mrs", "ms", "dr",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "north", "south", "east", "west", "med", "surg", "tele", "telemetry", "step", "down", "labor", "delivery",
    "emergency", "department", "unit", "floor", "wing", "covid", "english", "spanish", "christmas", "thanksgiving",
    "source", "candidate", "reference", "references",
    # Sentence openers that sit close to short names ("Could" and "Cole", "Did" and "Dina").
    "the", "this", "that", "these", "those", "there", "then", "they", "them", "their", "she", "he", "her", "his", "we",
    "you", "your", "our", "it", "its", "and", "but", "also", "after", "before", "when", "while", "since", "during",
    "could", "would", "should", "can", "cannot", "did", "does", "do", "had", "has", "have", "was", "were", "will",
    "not", "no", "yes", "yeah", "never", "always", "often", "once", "very", "really", "pretty", "quite", "maybe",
    "called", "came", "come", "clear", "clearly", "cover", "covered", "caught", "dates", "dated", "role", "roles",
    "recalled", "described", "said", "says", "gave", "give", "good", "great", "fine", "well", "only", "one", "two",
    "every", "each", "both", "most", "more", "much", "many", "some", "any", "all", "nothing", "something", "someone",
    "reliable", "reliability", "dependable", "nights", "night", "days", "day", "shift", "shifts", "patient", "patients",
}
WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def _vocabulary(allowed) -> set[str]:
    return {part for name in allowed if name for part in re.split(r"[\s\-']+", name.lower()) if part}


def _sentence_start(text: str, index: int) -> bool:
    before = text[:index].rstrip()
    return not before or before[-1] in ".!?:\"“"


def _suspect(token: str, vocabulary: set[str]) -> bool:
    if not token[0].isupper() or (len(token) > 1 and token.isupper()):
        return False
    parts = [part for part in re.split(r"[\-']", token.lower()) if part]
    base = parts[0] if parts else token.lower()
    return base not in vocabulary and base not in COMMON


def foreign_names(text: str, allowed) -> list[str]:
    """Capitalized words mid-sentence that are not part of an allowed name."""
    vocabulary = _vocabulary(allowed)
    return [m.group(0) for m in WORD.finditer(text or "") if not _sentence_start(text, m.start()) and _suspect(m.group(0), vocabulary)]


def _near(token: str, near) -> bool:
    """A misheard version of a known name: similar letters and nearly the same length."""
    lowered = token.lower()
    if len(lowered) < 3 or lowered in COMMON:
        return False
    for name in filter(None, near):
        other = name.lower()
        if lowered != other and abs(len(lowered) - len(other)) <= 2 and SequenceMatcher(None, lowered, other).ratio() >= 0.6:
            return True
    return False


def mask_names(text: str, allowed, near=()) -> str:
    """Replace unknown names with [name]. Misheard versions of known names are caught even at a sentence start."""
    if not text:
        return text
    vocabulary = _vocabulary(allowed)

    def replace(match: re.Match) -> str:
        token = match.group(0)
        if not _suspect(token, vocabulary):
            return token
        if _sentence_start(text, match.start()) and not _near(token, near):
            return token
        return "[name]"

    masked = WORD.sub(replace, text)
    return re.sub(r"\[name\](\s+\[name\])+", "[name]", masked)
