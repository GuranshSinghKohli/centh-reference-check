"""Concrete examples: specific events the reference described, counted from the transcript itself."""

from __future__ import annotations

import re

from app.report import locate_quote
from app.voice.progress import asks
from app.voice.prompt import RECALL_QUESTIONS
from app.voice.spelling import IDENTITY_ASKS

ACTION = re.compile(
    r"\b(\w{3,}ed|took|caught|picked|covered|called|led|ran|kept|got|brought|stepped|gave|found|spotted|stayed|came|"
    r"caught|stopped|trained|precepted|taught|built|wrote|held|drove|flagged|noticed|went|grew|learned|learnt|leads|"
    r"started leading|now leads)\b",
    re.I,
)
DETAIL = re.compile(
    r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|twice|patients?|shifts?|nights?|weeks?|weekends?|doses?|"
    r"medications?|doctors?|physicians?|family|families|code|rapid response|icu|transfer|blood pressure|surgery|"
    r"new hires?|orientation|huddles?|handoffs?|rounds|pharmacist|nursing assistants?|"
    r"january|february|march|april|may|june|july|august|september|october|november|december)\b",
    re.I,
)
MIN_WORDS = 6


def _is_event(sentence: str) -> bool:
    return len(sentence.split()) >= MIN_WORDS and bool(ACTION.search(sentence)) and bool(DETAIL.search(sentence))


def detect_examples(transcript: list[dict]) -> list[dict]:
    """One example per answer turn that tells of a specific event (an action and a concrete detail).

    Answers to the identity and recall questions (name, dates, role, supervisor) are facts, not examples.
    """
    examples: list[dict] = []
    question = ""
    turn: list[dict] = []

    def close_turn() -> None:
        if not turn or any(ask.search(question) for ask in IDENTITY_ASKS) or any(asks(question, text) for text in RECALL_QUESTIONS):
            return
        for line in turn:
            sentence = next((part for part in re.split(r"(?<=[.!?])\s+", line["text"]) if _is_event(part)), None)
            if sentence:
                examples.append({"quote": sentence, "t_seconds": line["t_seconds"]})
                return

    for line in transcript:
        if line["speaker"] == "agent":
            close_turn()
            turn = []
            question = line["text"]
        else:
            turn.append(line)
    close_turn()
    return examples


def _distinct(quotes: list[str]) -> list[str]:
    """One entry per example: a quote inside another one, or the same words again, is the same example."""
    kept: list[str] = []
    for quote in sorted({" ".join(re.findall(r"[a-z0-9']+", quote.lower())) for quote in quotes if quote}, key=len, reverse=True):
        if quote and not any(quote in longer for longer in kept):
            kept.append(quote)
    return kept


def count_examples(quotes: list[str], transcript: list[dict]) -> int:
    """The model's examples that are really in the call, never fewer than the events the transcript tells.

    Pass the transcript the model read. Only the count leaves this function, so an example in a line the guardrail
    later redacts still counts without its words being kept.
    """
    verified = _distinct([quote for quote in quotes if locate_quote(quote, transcript)])
    return max(len(verified), len(detect_examples(transcript)))
