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
    disclosure = ""
    if config.disclose_ai_and_recording:
        disclosure = (
            f"Start by saying you are an AI assistant from {company}, calling for {config.display_name}, "
            "and that the call is recorded. Wait for them to agree before any question.\n"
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
        f"{disclosure}"
        "Ask the recall questions first, in order, and do not skip them.\n"
        "You do not know the candidate's claimed title, dates, unit, or organization. "
        "Never guess them, never confirm a specific title or date they have not already said, "
        "and never read a claim to them.\n"
        "Do not ask about health, medical leave, disability, pregnancy, family status, age, "
        "religion, race, ethnicity, national origin, sexual orientation, gender identity, "
        "marital status, workers' compensation, or union activity. If they bring it up, "
        "do not follow it. Return to the next question.\n"
        f"Recall questions:\n{questions}\n"
        f"Then ask:\n{client_questions}\n"
        "Ask one question at a time. When an answer is vague, use the follow-up once.\n"
        f"{PATIENCE}\n"
        f"{NAME_ACCURACY}"
    )


PATIENCE = (
    "Turn-taking: references often pause to think. If an answer sounds unfinished (it trails off, stops mid-sentence, "
    "or ends with words like \"and\", \"so\", or \"um\"), say only \"Take your time\" and wait silently. "
    "Never move to the next question until the current one is answered or the reference says they are done "
    "or do not know. If they start talking while you are speaking, stop and listen."
)


NAME_ACCURACY = (
    "Name accuracy: when the reference says a person's name or an organization's name, ask them to spell it, "
    "then read the spelling back one letter at a time and ask them to confirm, for example: "
    "\"So that's G-U-R-A-N-S-H, correct?\" Use their correction if they give one. "
    "Ask only once per name, even if it comes up again. If they decline or do not want to spell it, "
    "say that is fine, move on, and treat that name as unconfirmed. Never spell a name for them first."
)


def first_message(config: ClientConfig, reference_name: str) -> str:
    company = spoken_company_name()
    if config.disclose_ai_and_recording:
        return (
            f"Hi {reference_name}, this is an AI assistant from {company}, calling for {config.display_name}. "
            "This call is recorded and is a reference check. Is now still a good time?"
        )
    return f"Hi {reference_name}, this is {company}, with a reference call for {config.display_name}. Is now a good time?"
