"""How far an interrupted interview got, so the next call asks only what is left."""

from __future__ import annotations

import re

from app.client_config import ClientConfig
from app.voice.prompt import RECALL_IDS, RECALL_QUESTIONS
from app.voice.spelling import IDENTITY_ASKS, verify_identity

STALL = re.compile(r"\b(moment|a second|a sec|hold on|let me think|give me a)\b|^\W*(um+|uh+|hmm+)\W*$", re.I)
NOT_MOVING_ON = re.compile(r"take your time|are you still there|could you repeat|say that again", re.I)
MID_SENTENCE = re.compile(r"\b(and|so|but|or|because|like|um+|uh+|the|a|an|to|of|with)\W*$", re.I)
MATCH_SHARE = 0.7


def question_texts(config: ClientConfig) -> dict[str, str]:
    texts = dict(zip(RECALL_IDS, RECALL_QUESTIONS))
    texts.update({question.id: question.text for question in config.questions})
    return texts


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z']+", text.lower()) if len(word) >= 4}


def _asks(agent_text: str, question: str) -> bool:
    """The agent paraphrases, so a line asks a question when it carries most words of one of its sentences."""
    said = _words(agent_text)
    for sentence in re.split(r"(?<=[.?!])\s+", question):
        key = _words(sentence)
        if key and len(key & said) >= MATCH_SHARE * len(key):
            return True
    return False


def _complete(answer: str) -> bool:
    """The transcriber ends a finished sentence with punctuation; a cut-off answer trails off."""
    text = answer.strip()
    return bool(re.search(r"[.!?]$", text)) and not MID_SENTENCE.search(text.rstrip(".!?"))


def answered_questions(transcript: list[dict], texts: dict[str, str]) -> list[str]:
    asked: list[tuple[int, str]] = []
    for index, line in enumerate(transcript):
        if line["speaker"] != "agent" or any(ask.search(line["text"]) for ask in IDENTITY_ASKS):
            continue
        qid = next((qid for qid, text in texts.items() if _asks(line["text"], text)), None)
        if qid is None:
            continue
        if asked and asked[-1][1] == qid:
            asked[-1] = (index, qid)
        else:
            asked.append((index, qid))
    answered: list[str] = []
    for position, (index, qid) in enumerate(asked):
        end = asked[position + 1][0] if position + 1 < len(asked) else len(transcript)
        replied = moved_on = False
        last_reply = ""
        for line in transcript[index + 1 : end]:
            if line["speaker"] == "reference" and not STALL.search(line["text"]):
                replied = True
                last_reply = line["text"]
            elif line["speaker"] == "agent" and replied and not NOT_MOVING_ON.search(line["text"]):
                moved_on = True
        # The last question asked: a full answer counts even if they hung up before the agent went on.
        finished = position + 1 == len(asked) and replied and _complete(last_reply)
        if replied and (moved_on or finished or position + 1 < len(asked)) and qid not in answered:
            answered.append(qid)
    return answered


def interview_progress(transcript: list[dict], config: ClientConfig, *, reference_name: str, organization: str | None) -> dict:
    return progress_across_calls([transcript], config, reference_name=reference_name, organization=organization)


def progress_across_calls(calls: list[list[dict]], config: ClientConfig, *, reference_name: str, organization: str | None) -> dict:
    """Answers are read call by call: a new call's greeting is not the agent moving on from a cut-off answer."""
    texts = question_texts(config)
    answered = {qid for call in calls for qid in answered_questions(call, texts)}
    identity = verify_identity([line for call in calls for line in call], reference_name=reference_name, organization=organization)
    spelled = [field for field, item in identity.items() if item["spelled"] and item["status"] != "unconfirmed"]
    # Settled either way, by a spoken match or a spelling: a resumed call does not ask again.
    identified = [field for field, item in identity.items() if item["status"] != "unconfirmed"]
    return {
        "identified": identified,
        "answered": [qid for qid in texts if qid in answered],
        "spelled": spelled,
        "remaining": [qid for qid in texts if qid not in answered],
    }
