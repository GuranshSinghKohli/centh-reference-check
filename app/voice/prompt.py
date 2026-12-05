"""The interviewer never hears what the candidate claimed."""

from __future__ import annotations

from app.client_config import ClientConfig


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
    disclosure = ""
    if config.disclose_ai_and_recording:
        disclosure = (
            f"Start by saying you are an AI assistant calling for {config.display_name}, "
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
        f"You are placing a reference call to {reference_name} about {candidate_name}.\n"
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
        "Ask one question at a time. When an answer is vague, use the follow-up once."
    )


def first_message(config: ClientConfig, reference_name: str) -> str:
    if config.disclose_ai_and_recording:
        return (
            f"Hi {reference_name}, this is an AI assistant calling for {config.display_name}. "
            "This call is recorded and is a reference check. Is now still a good time?"
        )
    return f"Hi {reference_name}, this is a reference call for {config.display_name}. Is now a good time?"
