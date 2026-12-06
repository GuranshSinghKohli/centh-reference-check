"""Protected-information pass. Store the category and timestamp, never the words."""

from __future__ import annotations

import os
import re

# Phrases, not single common words, so "age" inside another word does not fire.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("medical", re.compile(r"\b(medical leave|health condition|diagnosis|chemo|cancer|surgery|hospitalized|disability|disabled|on fmla|fmla)\b", re.I)),
    ("pregnancy_or_family", re.compile(r"\b(pregnant|pregnancy|maternity leave|paternity leave|new baby)\b", re.I)),
    ("age", re.compile(r"\b(\d{2}\s*years old|too old|too young)\b", re.I)),
    ("religion", re.compile(r"\b(church|mosque|synagogue|muslim|christian|jewish|hindu|religious practice)\b", re.I)),
    ("race_or_ethnicity", re.compile(r"\b(race|ethnicity|african american|white candidate|hispanic)\b", re.I)),
    ("national_origin", re.compile(r"\b(national origin|where (?:she|he|they) (?:is|are|was) from|immigrant status)\b", re.I)),
    ("sexual_orientation", re.compile(r"\b(sexual orientation|gay|lesbian|bisexual)\b", re.I)),
    ("gender_identity", re.compile(r"\b(transgender|gender identity)\b", re.I)),
    ("marital_status", re.compile(r"\b(married|divorced|single parent|marital status|husband|wife)\b", re.I)),
    ("workers_comp", re.compile(r"\b(workers'? comp|workers' compensation)\b", re.I)),
    ("union", re.compile(r"\b(union activity|union steward|labor union)\b", re.I)),
]

PROTECTED_CATEGORIES = [name for name, _ in PATTERNS]

# A patient's condition is clinical work, not something about the candidate: "she caught a wrong dose for a pregnant
# patient" is an example to keep. Only these phrases are set aside; "she was pregnant" is still redacted.
_CONDITION = r"(?:pregnant|pregnancy|surgery|cancer|chemo|disabled|disability|diagnosis|hospitalized)"
CLINICAL = re.compile(
    rf"\b{_CONDITION}\s+patients?\b"
    rf"|\bpatients?\s+(?:who|that)\s+(?:was|were|is|are|had|has)\s+(?:\w+\s+){{0,2}}?{_CONDITION}\b"
    rf"|\bpatients?\s+(?:after|with|from|post|before)\s+(?:a\s+|an\s+|her\s+|his\s+|their\s+)?{_CONDITION}\b",
    re.I,
)


PATIENT = re.compile(r"\bpatients?\b", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _protected(text: str, pattern: re.Pattern[str]) -> bool:
    return bool(pattern.search(CLINICAL.sub(" ", text)))


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _redact_spans(text: str, phrases: list[str]) -> str:
    """Redact only the sentences that carry a protected fact about the candidate; keep the rest of the answer.

    A model-flagged phrase that cannot be found in the line redacts the whole line: when unsure, redact."""
    wanted = [_words(phrase) for phrase in phrases if _words(phrase)]
    sentences = SENTENCE.split(text)
    if any(not any(phrase in _words(sentence) for sentence in sentences) for phrase in wanted):
        return "[redacted]"
    kept: list[str] = []
    for sentence in sentences:
        if any(_protected(sentence, pattern) for _, pattern in PATTERNS) or any(phrase in _words(sentence) for phrase in wanted):
            if not kept or kept[-1] != "[redacted]":
                kept.append("[redacted]")
        else:
            kept.append(sentence)
    return " ".join(kept)


def _keyword_hits(transcript: list[dict]) -> list[dict]:
    found: list[dict] = []
    seen: set[tuple[str, float]] = set()
    for line in transcript:
        if line.get("speaker") != "reference":
            continue
        text = line.get("text") or ""
        stamp = float(line.get("t_seconds") or 0)
        for category, pattern in PATTERNS:
            if _protected(text, pattern):
                key = (category, round(stamp, 1))
                if key not in seen:
                    seen.add(key)
                    found.append({"category": category, "t_seconds": stamp})
    return found


def _llm_hits(transcript: list[dict]) -> list[dict]:
    if not os.getenv("OPENAI_API_KEY"):
        return []
    from app.llm import redact_with_llm

    try:
        return redact_with_llm(transcript)
    except Exception:
        return []


def detect_redactions(transcript: list[dict], *, allow_llm: bool = True) -> list[dict]:
    """One hit per category and line. Model hits carry the phrases to redact, in memory only."""
    hits = _keyword_hits(transcript)
    if allow_llm:
        by_key = {(item["category"], round(float(item["t_seconds"]), 1)): item for item in hits}
        for item in _llm_hits(transcript):
            category = item.get("category")
            if category not in PROTECTED_CATEGORIES:
                continue
            phrase = (item.get("phrase") or "").strip()
            # A patient's condition is the candidate's clinical work, whatever the model thought.
            if phrase and (CLINICAL.search(phrase) or PATIENT.search(phrase)):
                continue
            stamp = float(item.get("t_seconds") or 0)
            hit = by_key.setdefault((category, round(stamp, 1)), {"category": category, "t_seconds": stamp})
            if hit not in hits:
                hits.append(hit)
            if phrase:
                hit.setdefault("phrases", []).append(phrase)
            else:
                hit["whole_line"] = True
    return hits


def scrub_transcript(transcript: list[dict], redactions: list[dict]) -> list[dict]:
    """Keyword hits are found again sentence by sentence; a model hit redacts the sentence holding its phrase,
    or the whole line when it came without one."""
    phrases: dict[float, list[str]] = {}
    whole: set[float] = set()
    for item in redactions:
        stamp = round(float(item["t_seconds"]), 1)
        phrases.setdefault(stamp, []).extend(item.get("phrases") or [])
        if item.get("whole_line"):
            whole.add(stamp)
    cleaned = []
    for line in transcript:
        stamp = round(float(line.get("t_seconds") or 0), 1)
        text = line.get("text") or ""
        keyword = any(_protected(text, pattern) for _, pattern in PATTERNS)
        if stamp in whole or (stamp in phrases and not phrases[stamp] and not keyword):
            text = "[redacted]"
        else:
            scrubbed = _redact_spans(text, phrases.get(stamp, []))
            missed = "[redacted]" not in scrubbed and keyword
            text = "[redacted]" if missed else scrubbed
        cleaned.append({**line, "text": text})
    return cleaned


def scrub_plain(text: str | None) -> str | None:
    if text is None:
        return None
    scrubbed = _redact_spans(text, [])
    if "[redacted]" not in scrubbed and any(_protected(text, pattern) for _, pattern in PATTERNS):
        return "[redacted]"
    return scrubbed
