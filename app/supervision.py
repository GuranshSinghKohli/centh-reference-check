"""Whether the reference supervised the candidate, read from what they said rather than left to the model alone."""

from __future__ import annotations

import re

PRONOUNS = ["her", "him", "them", "his", "their", "the candidate"]


def _who(candidate_name: str | None) -> str:
    """The candidate as a reference names them: a pronoun, their first name, or their full name."""
    names = [name for name in {(candidate_name or "").strip(), (candidate_name or "").strip().split(" ")[0]} if name]
    return "(?:" + "|".join([*PRONOUNS, *(re.escape(name) for name in sorted(names, key=len, reverse=True))]) + ")"


def _supervised(who: str) -> re.Pattern[str]:
    return re.compile(
        rf"\bi was {who}(?:'s)? (?:direct |immediate )?(?:supervisor|manager|nurse manager|charge nurse|boss)\b"
        rf"|\bi (?:directly )?supervised {who}\b"
        rf"|\b(?:charge nurse|supervisor|manager) over {who}\b"
        rf"|\b(?:she|he|they|{who}) reported (?:directly )?to me\b"
        r"|\bunder my supervision\b"
        r"|\bi was (?:the|her|his|their) charge nurse\b"
        # The transcriber garbles the possessive ("I was team is direct supervisor" for "Jamie's"): "direct" or
        # "immediate" right after one or two words still says whose supervisor they were.
        r"|\bi was (?!not\b|never\b)(?:[a-z]+(?:'s)? ){1,2}(?:direct|immediate) (?:supervisor|manager)\b",
        re.I,
    )


def _not_supervised(who: str) -> re.Pattern[str]:
    return re.compile(
        rf"\bi (?:was not|wasn't|was never) (?:{who}(?:'s)? )?(?:direct |immediate )?(?:supervisor|manager|charge nurse|boss)\b"
        rf"|\bi (?:did not|didn't|never) supervise {who}\b"
        r"|\b(?:someone else|another (?:nurse|manager)) supervised\b"
        rf"|\b(?:she|he|they|{who}) reported to (?:someone else|another|the (?:unit|nurse) manager)\b",
        re.I,
    )
# The supervision question and its yes/no follow-up, not "a concrete situation with other staff or a supervisor".
ASKS_SUPERVISION = re.compile(r"\bdid you supervise\b|\bwere you .{0,40}\b(?:supervisor|manager|boss)\b", re.I)
# "I was ..." alone is not a yes: "I was on time to provide you" is the transcriber's garble.
YES = re.compile(r"^\W*(yes|yeah|yep|yup|correct|i did|that's right|that is right)\b", re.I)
NO = re.compile(r"^\W*(no|nope|i didn't|i did not|i wasn't|i was not)\b", re.I)


def supervision_said(transcript: list[dict], candidate_name: str | None = None) -> bool | None:
    """True or False when the reference said it plainly; None when the transcript does not settle it."""
    who = _who(candidate_name)
    said = [line["text"] for line in transcript if line.get("speaker") == "reference"]
    if any(_not_supervised(who).search(text) for text in said):
        return False
    if any(_supervised(who).search(text) for text in said):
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


def supervisor_confirmed(transcript: list[dict], candidate_name: str | None = None) -> bool:
    """Only what the transcript shows: the model's reading alone is not credited, so a re-score cannot flip it."""
    return supervision_said(transcript, candidate_name) is True
