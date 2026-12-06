"""LLM extracts and drafts. Callers validate with these Pydantic models."""

from __future__ import annotations

import os
from typing import Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError, field_validator


class ExtractedReference(BaseModel):
    name: str
    phone: str
    email: str | None = None
    relationship: str | None = None
    is_supervisor: bool = False
    organization: str | None = None
    unit: str | None = None
    reference_title: str | None = None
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


class NameSpelling(BaseModel):
    name: str
    kind: Literal["person", "organization"]
    spelled: str | None = None
    confirmed: bool = False


class QuestionAnswer(BaseModel):
    question_id: str
    answer: str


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
    # A list, not a dict: OpenAI strict structured outputs reject open-ended objects.
    answers: list[QuestionAnswer] = Field(default_factory=list)
    name_spellings: list[NameSpelling] = Field(default_factory=list)

    @field_validator("answers", mode="before")
    @classmethod
    def answers_from_mapping(cls, value):
        if isinstance(value, dict):
            return [{"question_id": key, "answer": answer} for key, answer in value.items()]
        return value

    def answer_map(self) -> dict[str, str]:
        return {item.question_id: item.answer for item in self.answers}


class RedactionItem(BaseModel):
    category: str
    t_seconds: float
    # Used in memory to redact only that span; never stored.
    phrase: str


class RedactionList(BaseModel):
    items: list[RedactionItem] = Field(default_factory=list)


class NarrativeDraft(BaseModel):
    narrative: str


class LLMError(Exception):
    """The model could not produce a valid result. Callers fall back to rules or review."""


Model = TypeVar("Model", bound=BaseModel)
ATTEMPTS = 2
SEED = 7


def _client():
    from openai import OpenAI

    return OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=float(os.getenv("OPENAI_TIMEOUT_SECONDS", "20")),
        # Retries happen in _parse, so one slow call cannot turn into three.
        max_retries=0,
    )


def _model() -> str:
    return os.getenv("OPENAI_MODEL") or "gpt-4o-mini"


def _transient(exc: Exception) -> bool:
    import openai

    if isinstance(exc, (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)):
        return True
    return isinstance(exc, (ValidationError, LLMError))


def _parse(system: str, user: str, response_format: type[Model]) -> Model:
    import openai

    client = _client()
    last: Exception | None = None
    for attempt in range(ATTEMPTS):
        try:
            completion = client.chat.completions.parse(
                model=_model(),
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format=response_format,
                # The same transcript must score the same on every re-score.
                temperature=0,
                seed=SEED,
            )
            message = completion.choices[0].message
            if getattr(message, "refusal", None):
                raise LLMError(f"model refused: {message.refusal}")
            if message.parsed is None:
                raise LLMError("model returned no parsed output")
            return response_format.model_validate(message.parsed.model_dump())
        except (openai.OpenAIError, ValidationError, LLMError) as exc:
            last = exc
            if not _transient(exc):
                break
    raise LLMError(f"{type(last).__name__}: {last}"[:300]) from last


def _transcript_lines(transcript: list[dict]) -> str:
    return "\n".join(f"[{line.get('t_seconds', 0)}] {line.get('speaker')}: {line.get('text')}" for line in transcript)


def extract_references_llm(body: str) -> ExtractedReferenceList:
    return _parse(
        "Extract reference contacts from a candidate SMS. "
        "A supervisor is someone who managed the candidate. "
        "relationship is how the person relates to the candidate (supervisor, manager, coworker, preceptor). "
        "reference_title is the reference's own job title, e.g. 'Dana Cole, charge nurse (my supervisor)' gives "
        "reference_title='charge nurse', relationship='supervisor', is_supervisor=true. "
        "claimed_title is only a title the candidate says they themselves held; never put the reference's "
        "title there, and leave it null when the candidate states none. "
        "Dates should stay as written. Copy phone numbers exactly as written and never invent one; "
        "use an empty string when a person has no phone. "
        "organization is the employer (a hospital, clinic, agency, or company). A unit, ward, floor, or "
        "department such as '4 West', 'ICU', 'Med-Surg', or 'ED' goes in unit, never in organization. "
        "When the reply says 'same hospital', 'same place', or 'same company', set organization to the "
        "organization of the person mentioned before them.",
        body,
        ExtractedReferenceList,
    )


def extract_interview_llm(transcript: list[dict], question_ids: list[str]) -> InterviewExtract:
    return _parse(
        "Extract what the reference recalled. Do not infer the candidate's claimed "
        "title or dates; only use what the reference said. Every finding quote must be "
        "copied from the transcript word for word, keeping the transcriber's mistakes; never fix or paraphrase it. "
        "supervisor_confirmed is true when the reference says they supervised the candidate, for example "
        "'I was her supervisor', 'I supervised her', 'I was her charge nurse', 'charge nurse over her', 'she reported to me', "
        "or a yes to the supervision question; false when they say someone else supervised. "
        "concrete_examples lists each specific situation, action, or outcome the reference described: something the candidate "
        "did on a particular occasion, such as covering extra shifts, catching a medication error, or calling a rapid response, "
        "and growth over time, such as learning to speak up in huddles and now leading handoffs. "
        "Give one entry per event, quoting the reference's own line. General praise like 'she was reliable' is not an example. "
        "Write recalled_from and recalled_to as YYYY-MM when a month and year are said, reading a spoken year the "
        "transcriber split, like '20 24' or '20, 24', as 2024. "
        "Question ids to answer if present: "
        + ", ".join(question_ids)
        + ". Leave red_flags empty unless they described patient safety, a termination, "
        "or a reliability problem. Do not include protected characteristics in findings. "
        "For name_spellings, list each person or organization name the agent asked the reference to spell: "
        "the name, kind, the letters as spelled (or null if they declined), and confirmed=true only if the "
        "reference agreed with the read-back.",
        _transcript_lines(transcript),
        InterviewExtract,
    )


def draft_narrative_llm(packet: str) -> str:
    return _parse(
        "Write a hiring-team narrative of at most five factual sentences from the supplied findings only. "
        "No opinions, filler, or advice. "
        "Each sentence either states the recommendation and scores or restates one listed finding; add no other facts. "
        "Refer to the candidate by the full name given after 'Candidate:', exactly as written. "
        "Do not name any other person or organization unless it appears after 'Reference:'. "
        "Do not change the recommendation or the scores. Do not mention health, "
        "disability, pregnancy, age, religion, race, national origin, sexual orientation, "
        "gender identity, marital status, workers' compensation, or union activity.",
        packet,
        NarrativeDraft,
    ).narrative.strip()


def redact_with_llm(transcript: list[dict]) -> list[dict]:
    parsed = _parse(
        "Identify protected characteristics of the CANDIDATE that a reference volunteered: medical or disability, "
        "pregnancy or family status, age, religion, race or ethnicity, national origin, "
        "sexual orientation, gender identity, marital status, workers' compensation, or union activity. "
        "A patient's condition (a pregnant patient, a wrong dose for a kidney patient, a patient after surgery) is "
        "clinical work the candidate did, never protected information; do not return it. "
        "For each item return the category, the timestamp of the line, and phrase: the shortest words from that line that "
        "carry the protected fact, copied exactly.",
        _transcript_lines(transcript),
        RedactionList,
    )
    return [item.model_dump() for item in parsed.items]
