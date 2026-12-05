"""LLM extracts and drafts. Callers validate with these Pydantic models."""

from __future__ import annotations

import os
from typing import Literal

from pydantic import BaseModel, Field


class ExtractedReference(BaseModel):
    name: str
    phone: str
    email: str | None = None
    relationship: str | None = None
    is_supervisor: bool = False
    organization: str | None = None
    claimed_title: str | None = None
    claimed_from: str | None = None
    claimed_to: str | None = None


class ExtractedReferenceList(BaseModel):
    references: list[ExtractedReference] = Field(default_factory=list)


class QuoteRef(BaseModel):
    quote: str
    t_seconds: float


class FindingDraft(BaseModel):
    claim: str
    quote: str
    t_seconds: float
    sentiment: Literal["positive", "neutral", "negative"] = "neutral"


class InterviewExtract(BaseModel):
    recalled_title: str | None = None
    recalled_from: str | None = None
    recalled_to: str | None = None
    relationship_confirmed: bool = False
    supervisor_confirmed: bool = False
    would_rehire: Literal["yes", "hesitant", "no", "unknown"] = "unknown"
    red_flags: list[Literal["patient_safety", "termination", "reliability"]] = Field(default_factory=list)
    mostly_generic: bool = False
    concrete_examples: list[QuoteRef] = Field(default_factory=list)
    findings: list[FindingDraft] = Field(default_factory=list)
    answers: dict[str, str] = Field(default_factory=dict)


class RedactionItem(BaseModel):
    category: str
    t_seconds: float


class RedactionList(BaseModel):
    items: list[RedactionItem] = Field(default_factory=list)


class NarrativeDraft(BaseModel):
    narrative: str


def _client():
    from openai import OpenAI

    return OpenAI(api_key=os.environ["OPENAI_API_KEY"])


def _model() -> str:
    return os.getenv("OPENAI_MODEL", "gpt-4o-mini")


def extract_references_llm(body: str) -> ExtractedReferenceList:
    completion = _client().beta.chat.completions.parse(
        model=_model(),
        messages=[
            {
                "role": "system",
                "content": (
                    "Extract reference contacts from a candidate SMS. "
                    "A supervisor is someone who managed the candidate. "
                    "Dates should stay as written. Do not invent a phone number."
                ),
            },
            {"role": "user", "content": body},
        ],
        response_format=ExtractedReferenceList,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise ValueError("model returned no reference list")
    return parsed


def extract_interview_llm(transcript: list[dict], question_ids: list[str]) -> InterviewExtract:
    lines = "\n".join(
        f"[{line.get('t_seconds', 0)}] {line.get('speaker')}: {line.get('text')}" for line in transcript
    )
    completion = _client().beta.chat.completions.parse(
        model=_model(),
        messages=[
            {
                "role": "system",
                "content": (
                    "Extract what the reference recalled. Do not infer the candidate's claimed "
                    "title or dates; only use what the reference said. Every finding quote must be "
                    "copied from the transcript. Question ids to answer if present: "
                    + ", ".join(question_ids)
                    + ". Leave red_flags empty unless they described patient safety, a termination, "
                    "or a reliability problem. Do not include protected characteristics in findings."
                ),
            },
            {"role": "user", "content": lines},
        ],
        response_format=InterviewExtract,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise ValueError("model returned no interview extract")
    return parsed


def draft_narrative_llm(packet: str) -> str:
    completion = _client().beta.chat.completions.parse(
        model=_model(),
        messages=[
            {
                "role": "system",
                "content": (
                    "Write a short hiring-team narrative from the supplied findings only. "
                    "Do not change the recommendation or the scores. Do not mention health, "
                    "disability, pregnancy, age, religion, race, national origin, sexual orientation, "
                    "gender identity, marital status, workers' compensation, or union activity."
                ),
            },
            {"role": "user", "content": packet},
        ],
        response_format=NarrativeDraft,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise ValueError("model returned no narrative")
    return parsed.narrative.strip()


def redact_with_llm(transcript: list[dict]) -> list[dict]:
    lines = "\n".join(
        f"[{line.get('t_seconds', 0)}] {line.get('speaker')}: {line.get('text')}" for line in transcript
    )
    completion = _client().beta.chat.completions.parse(
        model=_model(),
        messages=[
            {
                "role": "system",
                "content": (
                    "Identify protected information a reference volunteered: medical or disability, "
                    "pregnancy or family status, age, religion, race or ethnicity, national origin, "
                    "sexual orientation, gender identity, marital status, workers' compensation, or "
                    "union activity. Return only the category and the timestamp. Do not quote the words."
                ),
            },
            {"role": "user", "content": lines},
        ],
        response_format=RedactionList,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        return []
    return [item.model_dump() for item in parsed.items]
