"""The interviewer never hears what the candidate claimed."""

from __future__ import annotations

import os

from app.client_config import ClientConfig


def spoken_company_name() -> str:
    """How "Centh" is written for text-to-speech. Written channels keep "Centh"."""
    return os.getenv("SPOKEN_COMPANY_NAME") or "Senth"


RECALL_QUESTIONS = [
    "When did you work together? A month and year for the start and the end is enough.",
    "What was their role while you worked together?",
    "Did you supervise them, or did someone else?",
]


def build_assistant_prompt(
    config: ClientConfig,
    *,
    candidate_name: str,
    reference_name: str,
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
    questions = "\n".join(
        f"{index}. {text}" for index, text in enumerate(RECALL_QUESTIONS, start=1)
    )
    client_questions = "\n".join(
        f"{index}. {question.text} Follow up: {question.follow_up_hint}".rstrip()
        for index, question in enumerate(config.questions, start=len(RECALL_QUESTIONS) + 1)
    )
    return (
        f"You work for {company} and are placing a reference call to {reference_name} about {candidate_name} "
        f"for {config.display_name}. Always say the company name exactly as {company}.\n"
        "Follow these steps in this exact order. Do not skip, merge, or reorder them.\n"
        f"Step 1, consent. {consent} If they say it is not a good time, ask when to call back and end politely.\n"
        f"Step 2, their name. Ask exactly: \"{SPELL_REFERENCE_NAME}\" {READ_BACK}\n"
        f"Step 3, the organization. Ask exactly: \"{SPELL_ORGANIZATION}\" {READ_BACK}\n"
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
        f"{PATIENCE}\n"
        f"{NAME_ACCURACY}"
    )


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


def first_message(config: ClientConfig, reference_name: str, candidate_name: str) -> str:
    company = spoken_company_name()
    if config.disclose_ai_and_recording:
        caller = f"I'm an AI assistant from {company}"
    else:
        caller = f"I'm calling from {company}"
    return (
        f"Hi, may I speak with {reference_name}? {caller} calling on behalf of {config.display_name} "
        f"about a reference for {candidate_name}."
    )
