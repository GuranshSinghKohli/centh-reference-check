"""Display copies of stored text. Stored transcripts stay exactly as transcribed, for audit."""

from __future__ import annotations

import re

from app.voice.prompt import spoken_company_name

COMPANY = "Centh"
# How transcribers have written the spoken company name.
HEARD_AS = ["Senth", "Sennth", "Synth", "Cent"]


def _company_pattern() -> re.Pattern:
    variants = {spoken_company_name(), *HEARD_AS}
    alternatives = "|".join(sorted((re.escape(v) for v in variants if v), key=len, reverse=True))
    return re.compile(rf"\b(?:{alternatives})\b", re.I)


def display_text(text: str | None, speaker: str = "agent") -> str | None:
    """The agent only ever says our company name, so its variants become "Centh". Reference lines are left alone."""
    if not text or speaker != "agent":
        return text
    return _company_pattern().sub(COMPANY, text)


def display_transcript(transcript: list[dict] | None) -> list[dict]:
    return [{**line, "text": display_text(line.get("text"), line.get("speaker", ""))} for line in transcript or []]


def display_quote(quote: str, transcript: list[dict]) -> str:
    """A quote taken from an agent line is shown with the company name fixed."""
    for line in transcript:
        if line.get("speaker") == "agent" and quote.strip().lower() in (line.get("text") or "").lower():
            return display_text(quote, "agent") or quote
    return quote
