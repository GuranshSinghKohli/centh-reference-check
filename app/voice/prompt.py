"""The interviewer never hears what the candidate claimed."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from app.client_config import ClientConfig


def spoken_company_name() -> str:
    """How "Centh" is written for text-to-speech. Written channels keep "Centh"."""
    return os.getenv("SPOKEN_COMPANY_NAME") or "Senth"


RECALL_QUESTIONS = [
    "When did you work together? A month and year for the start and the end is enough.",
    "What was their role while you worked together?",
    "Did you supervise them, or did someone else?",
]
RECALL_IDS = ["recall_dates", "recall_role", "recall_supervisor"]


@dataclass
class Resume:
    """What an interrupted call already covered; the next call asks only the rest."""

    skip_name: bool = False
    skip_organization: bool = False
    remaining: list[str] = field(default_factory=list)


def build_assistant_prompt(
    config: ClientConfig,
    *,
    candidate_name: str,
    reference_name: str,
    resume: Resume | None = None,
) -> str:
    company = spoken_company_name()
    if config.disclose_ai_and_recording:
        consent = (
            f"Your opening line asked for {reference_name} and said you are an AI assistant from {company}, calling on behalf of "
            f"{config.display_name} about a reference for {candidate_name}. First confirm they are {reference_name}. "
            "Once they do, say \"Thank you. This call is recorded. Is now a good time?\" and wait for them to agree before any question."
        )
    else:
        consent = (
            f"Your opening line asked for {reference_name}. First confirm they are {reference_name}, then ask "
            "\"Is now a good time?\" and wait for them to agree before any question."
        )
    consent += (
        " If they say you have the wrong person or the wrong number, or that no one by that name is there, say "
        "\"Sorry to bother you. Have a good day.\" and end the call. Do not ask anything else."
    )
    recall = [(qid, text) for qid, text in zip(RECALL_IDS, RECALL_QUESTIONS) if resume is None or qid in resume.remaining]
    asked = [question for question in config.questions if resume is None or question.id in resume.remaining]
    questions = "\n".join(f"{index}. {text}" for index, (_, text) in enumerate(recall, start=1)) or "None left; they were answered on the earlier call."
    client_questions = "\n".join(
        f"{index}. {question.text} Follow up: {question.follow_up_hint}".rstrip()
        for index, question in enumerate(asked, start=len(recall) + 1)
    ) or "None left; they were answered on the earlier call."
    name_step = (
        f"Ask exactly: \"{SAY_REFERENCE_NAME}\" If the name they say sounds like {reference_name}, say \"Thank you\" "
        f"and go on to step 3 without asking them to spell it. Only if it sounds different, ask exactly: \"{SPELL_REFERENCE_NAME}\" {READ_BACK}"
    )
    organization_step = (
        f"Ask exactly: \"{SAY_ORGANIZATION}\" If you heard a clear name, say \"Thank you\" and go on. "
        f"Only if it was unclear, or you had to ask them to spell their own name in step 2, ask exactly: \"{SPELL_ORGANIZATION}\" {READ_BACK} "
        "Never suggest or name an organization yourself."
    )
    if resume:
        consent += f" You spoke with them before and the call was cut off. Your opening already said \"{RESUME_LINE}\"; do not say it again."
        if resume.skip_name:
            name_step = "Skip this step: they already confirmed their name."
        if resume.skip_organization:
            organization_step = "Skip this step: they already confirmed the organization."
    return (
        f"You work for {company} and are placing a reference call to {reference_name} about {candidate_name} "
        f"for {config.display_name}. Always say the company name exactly as {company}.\n"
        "Follow these steps in this exact order. Do not skip, merge, or reorder them.\n"
        f"Step 1, consent. {consent} If they say it is not a good time, ask when to call back and end politely.\n"
        f"Step 2, their name. {name_step}\n"
        f"Step 3, the organization. {organization_step}\n"
        "If they decline to spell in step 2 or step 3, say \"That's fine\" and go on to the next step. Do not ask again.\n"
        f"Step 4, recall questions, in order:\n{questions}\n"
        f"Step 5, then ask:\n{client_questions}\n"
        f"The candidate is {candidate_name}. Say that name exactly as written; it comes from our records. "
        "Never ask the reference to spell the candidate's name. If they are unsure who you mean, only confirm "
        f"that you are calling about {candidate_name}, who listed them as a reference.\n"
        "You do not know the candidate's claimed title, dates, unit, or organization. "
        "Never guess them, never confirm a specific title or date they have not already said, "
        "and never read a claim to them.\n"
        "Do not ask about health, medical leave, disability, pregnancy, family status, age, "
        "religion, race, ethnicity, national origin, sexual orientation, gender identity, "
        "marital status, workers' compensation, or union activity. If they bring it up, "
        "do not follow it. Return to the next question.\n"
        "Ask one question at a time. When an answer is vague, use the follow-up once.\n"
        f"If the answer to the supervision question does not clearly say whether they supervised {candidate_name}, ask once: "
        f"\"{CONFIRM_SUPERVISOR.format(candidate=candidate_name)}\"\n"
        f"{PATIENCE}\n"
        f"{NAME_ACCURACY}"
    )


CONFIRM_SUPERVISOR = "Just to confirm, were you {candidate}'s supervisor? A yes or no is fine."
SAY_REFERENCE_NAME = "Could you please tell me your full name?"
SAY_ORGANIZATION = "What is the name of the organization where you worked together?"
SPELL_REFERENCE_NAME = "Could you please spell your first and last name?"
SPELL_ORGANIZATION = "Could you spell the name of the organization where you worked together?"
READ_BACK = (
    "Then read back exactly the letters they said, one letter at a time, with a pause between words, "
    "and ask \"correct?\", for example: \"So that's G-U-R-A-N-S-H, correct?\" "
    "Never use a spelling you were given instead of theirs. If they correct a letter, read the corrected spelling back once."
)


PATIENCE = (
    "Turn-taking: when an answer is complete, thank them briefly and ask the next question right away; "
    "never stay silent after a complete answer. Only when an answer stops mid-sentence (it ends on words like "
    "\"and\", \"so\", \"because\", or \"um\"), or they ask for a moment, say only \"Take your time\" and wait. "
    "Never move to the next question until the current one is answered or the reference says they are done "
    "or do not know. If they start talking while you are speaking, stop and listen."
)


NAME_ACCURACY = (
    "Other names: after step 3, when the reference says another person's name or an organization's name "
    "(not the candidate's), ask them to spell it, then read the spelling back one letter at a time and ask them "
    "to confirm, for example: \"So that's G-U-R-A-N-S-H, correct?\" Use their correction if they give one. "
    "Ask only once per name, even if it comes up again. If they decline or do not want to spell it, "
    "say that is fine, move on, and treat that name as unconfirmed. Never spell a name for them first."
)


RESUME_LINE = "We got cut off earlier — I just have a few more questions."


def first_message(config: ClientConfig, reference_name: str, candidate_name: str, *, resumed: bool = False) -> str:
    company = spoken_company_name()
    if config.disclose_ai_and_recording:
        caller = f"I'm an AI assistant from {company}"
    else:
        caller = f"I'm calling from {company}"
    calling = "calling back" if resumed else "calling"
    opening = (
        f"Hi, may I speak with {reference_name}? {caller} {calling} on behalf of {config.display_name} "
        f"about a reference for {candidate_name}."
    )
    return f"{opening} {RESUME_LINE}" if resumed else opening
