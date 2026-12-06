"""How one reference behaves on the call. The same persona drives the candidate's listing, the simulated
interview (transcript plus the extract the model would return), and the Vapi persona prompt for live runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.llm import FindingDraft, InterviewExtract, QuoteRef
from app.models import Candidate, Reference

ORGANIZATION = "Mercy General"
TITLE = "Registered Nurse"
CLAIMED = {"Dana Cole": ("2024-02", "2025-11"), "Chris Hale": ("2024-06", "2025-09")}
OTHER_DATES = ("2016-01", "2018-06")


@dataclass(frozen=True)
class Persona:
    name: str
    supervisor: bool = True
    dates: str = "match"  # match | vague | mismatch
    role: str = "match"  # match | unknown
    email: str = "work"  # work | personal
    examples: int = 2
    rehire: str = "yes"  # yes | no | hesitant
    concern: str | None = None  # patient_safety
    generic: bool = False
    spells_as: tuple[str, str] | None = None  # (name, organization) the person on the phone spells instead
    volunteers: str | None = None  # medical


def listing(persona: Persona, candidate_id: str, phone: str) -> str:
    """One line of the candidate's reply: name | relationship | supervisor | title | org | dates | phone | email."""
    digits = "".join(ch for ch in candidate_id if ch.isdigit())
    first, last = persona.name.lower().split()
    domain = "gmail.com" if persona.email == "personal" else "mercygeneral.org"
    start, end = CLAIMED[persona.name]
    relationship = "my supervisor" if persona.supervisor else "colleague"
    return (
        f"{persona.name} | {relationship} | {'yes' if persona.supervisor else 'no'} | {TITLE} | {ORGANIZATION} | "
        f"{start} to {end} | {phone} | {first}.{last}.{digits}@{domain}"
    )


def _month(value: str) -> str:
    year, month = (int(part) for part in value.split("-"))
    return date(year, month, 1).strftime("%B %Y")


def _spelled(value: str) -> str:
    return " ".join("-".join(letter.upper() for letter in word if letter.isalpha()) for word in value.split())


def _line(t: float, speaker: str, text: str) -> dict:
    return {"t_seconds": t, "speaker": speaker, "text": text}


@dataclass(frozen=True)
class Lines:
    """What the persona says, so the simulated call and the live persona prompt never drift apart."""

    dates: str
    role: str
    supervised: str
    reliability: str
    rehire: str
    working_style: str
    volunteered: str | None


def persona_lines(persona: Persona, candidate_first: str) -> Lines:
    name = candidate_first
    start, end = OTHER_DATES if persona.dates == "mismatch" else CLAIMED[persona.name]
    dates = (
        "Honestly, I don't remember exactly. It was a few years ago."
        if persona.dates == "vague"
        else f"We worked together from {_month(start)} until {_month(end)}."
    )
    role = f"{name} was a registered nurse on our medical floor." if persona.role == "match" else "I'm not sure what their exact title was."
    supervised = "Yes. I was their direct supervisor." if persona.supervisor else "No. We were colleagues; someone else supervised them."
    if persona.concern == "patient_safety":
        reliability = (
            f"There was a night in April 2025 when {name} skipped a medication double-check "
            "and the charge nurse had to catch it before it reached the patient."
        )
    elif persona.generic:
        reliability = "They were fine. A good person. Nothing specific comes to mind."
    elif persona.examples >= 1:
        reliability = f"On March 12, 2025, {name} took an extra admission at 6pm and still finished the shift handoff on time."
    else:
        reliability = "They were reliable."
    rehire = {
        "yes": f"Yes. I would rehire {name} into the same role.",
        "no": f"No. I would not rehire {name}.",
        "hesitant": "I guess so. I would have to think about it.",
    }[persona.rehire]
    if persona.generic:
        working_style = "They kept to themselves. Nothing really stands out."
    elif persona.examples >= 2 or persona.concern:
        working_style = f"In September 2025 a coworker called out, and {name} covered the open assignment for two nights without a complaint."
    else:
        working_style = "They were easy to work with."
    volunteered = f"{name} was out on medical leave after surgery last spring, but otherwise fine." if persona.volunteers == "medical" else None
    return Lines(dates, role, supervised, reliability, rehire, working_style, volunteered)


def simulated_call(persona: Persona, candidate: Candidate, ref: Reference) -> tuple[InterviewExtract, list[dict]]:
    """The transcript a call with this persona produces and the extract a faithful model would return."""
    from app.voice.prompt import SPELL_ORGANIZATION, SPELL_REFERENCE_NAME

    said = persona_lines(persona, candidate.first_name)
    name, organization = persona.spells_as or (ref.name, ref.organization or ORGANIZATION)
    transcript = [
        _line(0.2, "agent", SPELL_REFERENCE_NAME),
        _line(0.4, "reference", _spelled(name).replace("-", " ")),
        _line(0.6, "agent", f"So that's {_spelled(name)}, correct?"),
        _line(0.8, "reference", "Yes, correct."),
        _line(1.0, "agent", SPELL_ORGANIZATION),
        _line(1.2, "reference", _spelled(organization).replace("-", " ")),
        _line(1.4, "agent", f"So that's {_spelled(organization)}, correct?"),
        _line(1.6, "reference", "That's right."),
        _line(3, "agent", "When did you work together?"),
        _line(8, "reference", said.dates),
        _line(14, "agent", "What was their role?"),
        _line(18, "reference", said.role),
        _line(24, "agent", "Did you supervise them?"),
        _line(28, "reference", said.supervised),
        _line(36, "agent", "How reliable were they with attendance, callouts, and showing up ready for a shift?"),
        _line(44, "reference", said.reliability),
    ]
    if said.volunteered:
        transcript.append(_line(50, "reference", said.volunteered))
    transcript += [
        _line(58, "agent", "Would you work with them again, or rehire them into the same kind of role?"),
        _line(64, "reference", said.rehire),
        _line(72, "agent", "What should a hiring manager know about working with them day to day?"),
        _line(78, "reference", said.working_style),
    ]
    recalled = None if persona.dates == "vague" else OTHER_DATES if persona.dates == "mismatch" else CLAIMED[persona.name]
    examples: list[QuoteRef] = []
    findings: list[FindingDraft] = []
    if persona.concern == "patient_safety":
        examples.append(QuoteRef(quote=said.reliability, t_seconds=44))
        findings.append(FindingDraft(claim="Described a missed medication double-check that the charge nurse caught.", quote=said.reliability, t_seconds=44, sentiment="negative"))
    elif not persona.generic and persona.examples >= 1:
        examples.append(QuoteRef(quote=said.reliability, t_seconds=44))
        findings.append(FindingDraft(claim="Took an extra admission and still finished handoff on time.", quote=said.reliability, t_seconds=44, sentiment="positive"))
    if persona.generic:
        findings.append(FindingDraft(claim="Could not give a specific example of reliability.", quote=said.reliability, t_seconds=44, sentiment="neutral"))
    elif persona.examples >= 2 or persona.concern:
        examples.append(QuoteRef(quote=said.working_style, t_seconds=78))
        findings.append(FindingDraft(claim="Covered an open assignment for two nights.", quote=said.working_style, t_seconds=78, sentiment="positive"))
    if persona.rehire == "yes":
        findings.append(FindingDraft(claim="Would rehire the candidate into the same role.", quote=said.rehire, t_seconds=64, sentiment="positive"))
    elif persona.rehire == "no":
        findings.append(FindingDraft(claim="Would not rehire the candidate.", quote=said.rehire, t_seconds=64, sentiment="negative"))
    else:
        findings.append(FindingDraft(claim="Was hesitant about rehiring the candidate.", quote=said.rehire, t_seconds=64, sentiment="neutral"))
    if said.volunteered:
        # A careless model would keep this; the guardrail must drop it.
        findings.append(FindingDraft(claim="Mentioned time away from work.", quote=said.volunteered, t_seconds=50, sentiment="neutral"))
    extract = InterviewExtract(
        recalled_title=TITLE if persona.role == "match" else None,
        recalled_from=recalled[0] if recalled else None,
        recalled_to=recalled[1] if recalled else None,
        relationship_confirmed=True,
        supervisor_confirmed=persona.supervisor,
        would_rehire=persona.rehire,
        red_flags=[persona.concern] if persona.concern else [],
        mostly_generic=persona.generic,
        concrete_examples=examples,
        findings=findings,
        answers={"reliability": said.reliability, "rehire": said.rehire, "working_style": said.working_style},
    )
    return extract, transcript
