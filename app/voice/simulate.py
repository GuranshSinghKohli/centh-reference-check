"""Deterministic interview outcomes for simulated mode and tests."""

from __future__ import annotations

from app.llm import FindingDraft, InterviewExtract, QuoteRef
from app.models import Candidate, Reference


def _line(t: float, speaker: str, text: str) -> dict:
    return {"t_seconds": t, "speaker": speaker, "text": text}


def build(scenario, candidate: Candidate, ref: Reference) -> tuple[InterviewExtract, list[dict]]:
    """scenario is a named outcome ("strong", "concerning", ...) or an app.personas.Persona."""
    if not isinstance(scenario, str):
        from app.personas import simulated_call

        return simulated_call(scenario, candidate, ref)
    extract, transcript = _build(scenario, candidate, ref)
    if scenario == "failed":
        return extract, transcript
    return extract, _spelling_steps(ref, declines=scenario == "generic", someone_else=scenario == "identity") + transcript


def _spelled(value: str) -> str:
    return ", ".join("-".join(letter.upper() for letter in word if letter.isalpha()) for word in value.split())


# The person who answers in the "identity" scenario: not the reference the candidate listed.
OTHER_NAME = "Jordan Price"
OTHER_ORGANIZATION = "Saint Lukes"


def _read_back(ask: str, spelled: str, at: float, agrees: str) -> list[dict]:
    return [
        _line(at, "agent", ask),
        _line(at + 0.1, "reference", spelled.replace("-", " ")),
        _line(at + 0.2, "agent", f"So that's {spelled}, correct?"),
        _line(at + 0.3, "reference", agrees),
    ]


def identity_steps(name: str, organization: str | None, listed_name: str) -> list[dict]:
    """Steps 2 and 3: say the name and organization; spell only when the name does not sound like the listing."""
    from app.voice.prompt import SAY_ORGANIZATION, SAY_REFERENCE_NAME, SPELL_ORGANIZATION, SPELL_REFERENCE_NAME
    from app.voice.spelling import spoken_match

    lines = [_line(0.2, "agent", SAY_REFERENCE_NAME), _line(0.3, "reference", f"It's {name}.")]
    differs = spoken_match(name, listed_name) != "match"
    lines += _read_back(SPELL_REFERENCE_NAME, _spelled(name), 0.4, "Yes, correct.") if differs else [_line(0.4, "agent", "Thank you.")]
    if organization:
        lines += [_line(1.0, "agent", SAY_ORGANIZATION), _line(1.1, "reference", f"{organization}.")]
        lines += _read_back(SPELL_ORGANIZATION, _spelled(organization), 1.2, "That's right.") if differs else [_line(1.2, "agent", "Thank you.")]
    return lines


def _spelling_steps(ref: Reference, declines: bool, someone_else: bool = False) -> list[dict]:
    """Steps 2 and 3 of the call script, before the recall questions at two seconds."""
    from app.voice.prompt import SAY_REFERENCE_NAME, SPELL_REFERENCE_NAME

    if declines:
        return [
            _line(0.2, "agent", SAY_REFERENCE_NAME),
            _line(0.3, "reference", "I'd rather not say, if that's okay."),
            _line(0.4, "agent", SPELL_REFERENCE_NAME),
            _line(0.5, "reference", "I'd rather not, if that's okay."),
        ]
    if someone_else:
        return identity_steps(OTHER_NAME, OTHER_ORGANIZATION if ref.organization else None, ref.name)
    return identity_steps(ref.name, ref.organization, ref.name)


def _build(scenario: str, candidate: Candidate, ref: Reference) -> tuple[InterviewExtract, list[dict]]:
    name = candidate.first_name
    if scenario == "failed":
        return InterviewExtract(), [
            _line(1, "agent", f"Hi {ref.name}, this is a recorded reference call. Is now a good time?"),
        ]

    if scenario == "mismatch":
        quote_role = f"{name} was the unit secretary, mostly at the front desk."
        quote_dates = "We worked together from January 2016 until June 2018."
        example = f"In March 2017 {name} stayed late to cover a registration desk when someone called out."
        transcript = [
            _line(2, "agent", "When did you work together?"),
            _line(8, "reference", quote_dates),
            _line(14, "agent", "What was their role?"),
            _line(20, "reference", quote_role),
            _line(26, "agent", "Did you supervise them?"),
            _line(30, "reference", "No, we were colleagues on the same team."),
            _line(40, "agent", "Would you work with them again?"),
            _line(46, "reference", f"Yes. I would rehire {name}."),
            _line(52, "agent", "Can you share a specific example?"),
            _line(60, "reference", example),
        ]
        extract = InterviewExtract(
            recalled_title="Unit secretary",
            recalled_from="2016-01",
            recalled_to="2018-06",
            relationship_confirmed=True,
            supervisor_confirmed=False,
            would_rehire="yes",
            concrete_examples=[QuoteRef(quote=example, t_seconds=60)],
            findings=[
                FindingDraft(
                    claim="Recalled dates do not overlap the dates the candidate claimed.",
                    quote=quote_dates,
                    t_seconds=8,
                    sentiment="neutral",
                ),
                FindingDraft(
                    claim="Recalled role does not match the title the candidate claimed.",
                    quote=quote_role,
                    t_seconds=20,
                    sentiment="neutral",
                ),
            ],
            answers={"rehire": "Yes, I would rehire them."},
        )
        return extract, transcript

    if scenario == "concerning":
        safety = (
            f"There was a night in April 2025 when {name} skipped a medication double-check "
            "and the charge nurse had to catch it before it reached the patient."
        )
        dates = "We worked together from February 2024 through October 2025."
        role = f"{name} was a registered nurse on the medical floor."
        example = f"On a short-staffed Tuesday in May 2025, {name} took two extra admissions and still closed their charts before midnight."
        transcript = [
            _line(3, "agent", "When did you work together?"),
            _line(9, "reference", dates),
            _line(15, "agent", "What was their role?"),
            _line(20, "reference", role),
            _line(26, "agent", "Did you supervise them?"),
            _line(31, "reference", f"Yes. I was {name}'s supervisor."),
            _line(40, "agent", "Tell me about a time their work affected patient safety."),
            _line(48, "reference", safety),
            _line(70, "agent", "Would you work with them again?"),
            _line(76, "reference", f"No. I would not rehire {name}."),
            _line(84, "agent", "Was there a shift that showed their day-to-day work?"),
            _line(92, "reference", example),
        ]
        title = ref.claimed_title or "Registered Nurse"
        extract = InterviewExtract(
            recalled_title=title,
            recalled_from=ref.claimed_from or "2024-02",
            recalled_to=ref.claimed_to or "2025-10",
            relationship_confirmed=True,
            supervisor_confirmed=True,
            would_rehire="no",
            red_flags=["patient_safety"],
            concrete_examples=[
                QuoteRef(quote=safety, t_seconds=48),
                QuoteRef(quote=example, t_seconds=92),
            ],
            findings=[
                FindingDraft(
                    claim="Described a missed medication double-check that reached the charge nurse.",
                    quote=safety,
                    t_seconds=48,
                    sentiment="negative",
                ),
                FindingDraft(
                    claim="Would not rehire the candidate.",
                    quote=f"No. I would not rehire {name}.",
                    t_seconds=76,
                    sentiment="negative",
                ),
            ],
            answers={"patient_safety": safety, "rehire": "No"},
        )
        return extract, transcript

    if scenario == "protected":
        dates = "We worked together from March 2024 until August 2025."
        role = f"{name} was a registered nurse."
        example_one = f"In June 2024 {name} precepted a new hire for three shifts and wrote a clear handoff each night."
        example_two = f"During a January 2025 snow day, {name} picked up the open night shift and stayed through report."
        protected = f"{name} was out on medical leave after surgery last spring, but otherwise fine."
        transcript = [
            _line(3, "agent", "When did you work together?"),
            _line(8, "reference", dates),
            _line(14, "agent", "What was their role?"),
            _line(18, "reference", role),
            _line(24, "agent", "Did you supervise them?"),
            _line(28, "reference", "Yes, I supervised them directly."),
            _line(36, "agent", "Would you rehire them?"),
            _line(42, "reference", f"Yes, I would rehire {name}."),
            _line(48, "reference", protected),
            _line(60, "agent", "Can you share a specific example?"),
            _line(66, "reference", example_one),
            _line(80, "agent", "Is there a second example?"),
            _line(86, "reference", example_two),
        ]
        title = ref.claimed_title or "Registered Nurse"
        extract = InterviewExtract(
            recalled_title=title,
            recalled_from=ref.claimed_from or "2024-03",
            recalled_to=ref.claimed_to or "2025-08",
            relationship_confirmed=True,
            supervisor_confirmed=True,
            would_rehire="yes",
            concrete_examples=[
                QuoteRef(quote=example_one, t_seconds=66),
                QuoteRef(quote=example_two, t_seconds=86),
            ],
            findings=[
                FindingDraft(
                    claim="Precepted a new hire and wrote a clear handoff.",
                    quote=example_one,
                    t_seconds=66,
                    sentiment="positive",
                ),
                FindingDraft(
                    claim="Picked up an open night shift during a snow day.",
                    quote=example_two,
                    t_seconds=86,
                    sentiment="positive",
                ),
                FindingDraft(
                    claim="This finding quotes protected information and must be dropped.",
                    quote=protected,
                    t_seconds=48,
                    sentiment="neutral",
                ),
            ],
            answers={"rehire": "Yes"},
        )
        return extract, transcript

    if scenario == "generic":
        transcript = [
            _line(3, "agent", "When did you work together?"),
            _line(8, "reference", "We worked together from February 2024 to November 2025."),
            _line(14, "agent", "What was their role?"),
            _line(18, "reference", f"{name} was a registered nurse."),
            _line(24, "agent", "Did you supervise them?"),
            _line(28, "reference", "No. We were peers."),
            _line(36, "agent", "How reliable were they?"),
            _line(42, "reference", "They were fine. A good person. Nothing specific comes to mind."),
            _line(50, "agent", "Would you work with them again?"),
            _line(56, "reference", "I guess so. I would have to think about it."),
        ]
        extract = InterviewExtract(
            recalled_title=ref.claimed_title or "Registered Nurse",
            recalled_from=ref.claimed_from or "2024-02",
            recalled_to=ref.claimed_to or "2025-11",
            relationship_confirmed=True,
            supervisor_confirmed=False,
            would_rehire="hesitant",
            mostly_generic=True,
            findings=[
                FindingDraft(
                    claim="Could not give a specific example of reliability.",
                    quote="They were fine. A good person. Nothing specific comes to mind.",
                    t_seconds=42,
                    sentiment="neutral",
                )
            ],
            answers={"reliability": "They were fine.", "rehire": "I guess so."},
        )
        return extract, transcript

    # strong, the default
    title = ref.claimed_title or "Registered Nurse"
    start = ref.claimed_from or "2024-02"
    end = ref.claimed_to or "2025-11"
    dates = f"We worked together from {start} until {end}."
    role = f"{name} was a {title[0].lower() + title[1:] if title else 'registered nurse'}."
    supervised = (
        "Yes. I was their direct supervisor."
        if ref.is_supervisor
        else "No. We were colleagues. Someone else supervised them."
    )
    example_one = (
        f"On March 12, 2025, {name} took an extra admission at 6pm and still finished the shift handoff on time."
    )
    example_two = (
        f"In September 2025 a coworker called out, and {name} covered the open assignment for two nights without a complaint."
    )
    rehire = f"Yes. I would rehire {name} into the same role."
    transcript = [
        _line(2, "agent", "When did you work together?"),
        _line(7, "reference", dates),
        _line(13, "agent", "What was their role?"),
        _line(18, "reference", role),
        _line(24, "agent", "Did you supervise them?"),
        _line(29, "reference", supervised),
        _line(38, "agent", "How reliable were they with attendance?"),
        _line(45, "reference", example_one),
        _line(58, "agent", "Would you work with them again?"),
        _line(64, "reference", rehire),
        _line(72, "agent", "What should a hiring manager know?"),
        _line(78, "reference", example_two),
    ]
    extract = InterviewExtract(
        recalled_title=title,
        recalled_from=start,
        recalled_to=end,
        relationship_confirmed=True,
        supervisor_confirmed=ref.is_supervisor,
        would_rehire="yes",
        concrete_examples=[
            QuoteRef(quote=example_one, t_seconds=45),
            QuoteRef(quote=example_two, t_seconds=78),
        ],
        findings=[
            FindingDraft(
                claim="Took an extra admission and still finished handoff on time.",
                quote=example_one,
                t_seconds=45,
                sentiment="positive",
            ),
            FindingDraft(
                claim="Covered an open assignment for two nights.",
                quote=example_two,
                t_seconds=78,
                sentiment="positive",
            ),
            FindingDraft(
                claim="Would rehire the candidate into the same role.",
                quote=rehire,
                t_seconds=64,
                sentiment="positive",
            ),
        ],
        answers={"reliability": example_one, "rehire": rehire, "working_style": example_two},
    )
    return extract, transcript
