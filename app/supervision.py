"""Whether the reference supervised the candidate, read from what they said rather than left to the model alone."""

from __future__ import annotations

import re

PRONOUN = r"(?:her|him|them|elena|the candidate)"
SUPERVISED = re.compile(
    rf"\bi was {PRONOUN}(?:'s)? (?:direct |immediate )?(?:supervisor|manager|nurse manager|charge nurse|boss)\b"
    rf"|\bi (?:directly )?supervised {PRONOUN}\b"
    rf"|\b(?:charge nurse|supervisor|manager) over {PRONOUN}\b"
    r"|\b(?:she|he|they) reported (?:directly )?to me\b"
    r"|\bunder my supervision\b"
    r"|\bi was (?:the|her|his|their) charge nurse\b",
    re.I,
)
NOT_SUPERVISED = re.compile(
    rf"\bi (?:was not|wasn't|was never) {PRONOUN}(?:'s)? (?:direct )?(?:supervisor|manager|charge nurse|boss)\b"
    rf"|\bi (?:did not|didn't|never) supervise {PRONOUN}\b"
    r"|\b(?:someone else|another (?:nurse|manager)) supervised\b"
    r"|\b(?:she|he|they) reported to (?:someone else|another|the (?:unit|nurse) manager)\b",
    re.I,
)
# The supervision question and its yes/no follow-up, not "a concrete situation with other staff or a supervisor".
ASKS_SUPERVISION = re.compile(r"\bdid you supervise\b|\bwere you .{0,40}\b(?:supervisor|manager|boss)\b", re.I)
# "I was ..." alone is not a yes: "I was on time to provide you" is the transcriber's garble.
YES = re.compile(r"^\W*(yes|yeah|yep|yup|correct|i did|that's right|that is right)\b", re.I)
NO = re.compile(r"^\W*(no|nope|i didn't|i did not|i wasn't|i was not)\b", re.I)


def supervision_said(transcript: list[dict]) -> bool | None:
    """True or False when the reference said it plainly; None when the transcript does not settle it."""
    said = [line["text"] for line in transcript if line.get("speaker") == "reference"]
    if any(NOT_SUPERVISED.search(text) for text in said):
        return False
    if any(SUPERVISED.search(text) for text in said):
        return True
    answer = None
    for index, line in enumerate(transcript):
        if line.get("speaker") != "agent" or not ASKS_SUPERVISION.search(line.get("text") or ""):
            continue
        reply = next((later["text"] for later in transcript[index + 1 :] if later.get("speaker") == "reference"), "")
        # "Did you supervise them, or did someone else?" asks two things, so only a plain yes or no settles it.
        if YES.search(reply) and not NO.search(reply):
            answer = True
        elif NO.search(reply) and re.fullmatch(r"\W*(no|nope)\W*|\W*no[,.]? (i )?(didn't|did not|wasn't|was not)\b.*", reply, re.I):
            answer = False
    return answer


def supervisor_confirmed(transcript: list[dict]) -> bool:
    """Only what the transcript shows: the model's reading alone is not credited, so a re-score cannot flip it."""
    return supervision_said(transcript) is True
