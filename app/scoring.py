"""Two-axis confidence. Code computes the numbers. The model does not."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.normalize import dates_overlap, titles_match

SIGNAL_RANK = {"positive": 2, "mixed": 1, "concerning": 0}
LEVEL_RANK = {"high": 2, "medium": 1, "low": 0}
MAX_POINTS = 100
TITLE_POINTS = 15
UNANSWERED_POINTS = 10


@dataclass
class SourceScore:
    score: int
    level: str
    reasons: list[str] = field(default_factory=list)
    dates_overlap: bool | None = None
    title_match: bool | None = None
    title_status: str = "not_recalled"
    achievable: int = MAX_POINTS


# (rule id, label, points, text score_source puts in a reason when the rule earns its points)
RULES = [
    ("relationship", "Relationship confirmed on the call", 20, "relationship confirmed"),
    ("dates", "Recalled dates overlap the claim", 20, "recalled dates overlap"),
    ("title", "Recalled title matches the claim", TITLE_POINTS, "recalled title matches"),
    ("supervisor", "Supervisor confirmed on the call", 15, "supervisor confirmed"),
    ("email_domain", "Work email domain matches the organization", 15, "work email domain matches"),
    ("examples", "At least two concrete examples", 15, "at least two concrete examples"),
]
PENALTIES = [
    ("recall", "Could not recall dates or title", -20, "could not recall"),
    ("self_contact", "Reference contact matches the candidate", -40, "reference contact matches the candidate"),
    ("ring", "Reference contact used across candidates", -30, "reference contact is used across candidates"),
    ("identity", "Identity does not match the candidate's listing", -40, "identity does not match"),
    ("unanswered", "Required question not answered", -UNANSWERED_POINTS, "required question not answered"),
]
SUPERVISION_NOT_CONFIRMED = "Not credited: supervision not confirmed in the transcript"
MISSES = {"dates": "recalled dates do not overlap", "title": "recalled title does not match", "supervisor": "supervision not confirmed"}


def score_breakdown(reasons: list[str]) -> list[dict]:
    """Each rule's points earned out of possible, read back from the stored reasons."""
    lowered = [reason.lower() for reason in reasons or []]

    def said(text: str) -> str | None:
        return next((reason for reason in reasons or [] if text in reason.lower()), None)

    rows = []
    for rule_id, label, points, text in RULES:
        if rule_id == "title" and said("title check not applicable"):
            rows.append({"id": rule_id, "label": label, "possible": 0, "earned": 0, "status": "not_applicable", "note": "the candidate claimed no title"})
        elif said(text):
            rows.append({"id": rule_id, "label": label, "possible": points, "earned": points, "status": "earned", "note": None})
        else:
            miss = said(MISSES[rule_id]) if rule_id in MISSES else None
            rows.append({"id": rule_id, "label": label, "possible": points, "earned": 0, "status": "missed", "note": miss})
    for rule_id, label, points, text in PENALTIES:
        if count := sum(text in reason and reason.startswith("-") for reason in lowered):
            rows.append({"id": rule_id, "label": label, "possible": 0, "earned": points * count, "status": "penalty", "note": None})
    return rows


def percent_of_achievable(score: int, achievable: int | None) -> int:
    """Rows scored before achievable points were stored count out of the full 100."""
    total = achievable or MAX_POINTS
    return round(max(0, score) * 100 / total)


def level_for(score: int, high_min: int = 70, medium_min: int = 40) -> str:
    bounded = max(0, min(100, score))
    if bounded >= high_min:
        return "high"
    if bounded >= medium_min:
        return "medium"
    return "low"


def score_source(
    *,
    relationship_confirmed: bool,
    claimed_from: str | None,
    claimed_to: str | None,
    recalled_from: str | None,
    recalled_to: str | None,
    claimed_title: str | None,
    recalled_title: str | None,
    supervisor_confirmed: bool,
    email_domain_matches_org: bool | None,
    concrete_examples: int,
    equals_candidate_contact: bool,
    reference_ring: bool,
    identity_mismatch: bool = False,
    unanswered: list[str] | tuple[str, ...] = (),
    high_min: int = 70,
    medium_min: int = 40,
) -> SourceScore:
    score = 0
    reasons: list[str] = []
    overlap = dates_overlap(claimed_from, claimed_to, recalled_from, recalled_to)
    applicable = bool((claimed_title or "").strip())
    title = titles_match(claimed_title, recalled_title) if applicable else None
    title_status = "not_applicable" if not applicable else {True: "match", False: "mismatch", None: "not_recalled"}[title]

    if relationship_confirmed:
        score += 20
        reasons.append("+20 relationship confirmed on the call")
    if overlap is True:
        score += 20
        reasons.append("+20 recalled dates overlap the candidate's claim")
    elif overlap is False:
        reasons.append("recalled dates do not overlap the candidate's claim")
    if title_status == "match":
        score += TITLE_POINTS
        reasons.append("+15 recalled title matches the candidate's claim")
    elif title_status == "mismatch":
        reasons.append("recalled title does not match the candidate's claim")
    elif title_status == "not_applicable":
        reasons.append("title check not applicable: the candidate claimed no title (15 points excluded)")
    if supervisor_confirmed:
        score += 15
        reasons.append("+15 supervisor confirmed on the call")
    else:
        reasons.append(SUPERVISION_NOT_CONFIRMED)
    if email_domain_matches_org is True:
        score += 15
        reasons.append("+15 work email domain matches the organization")
    if concrete_examples >= 2:
        score += 15
        reasons.append("+15 at least two concrete examples")
    if title_status == "not_applicable":
        if overlap is None:
            score -= 20
            reasons.append("-20 could not recall dates")
    elif overlap is None or title is None:
        score -= 20
        reasons.append("-20 could not recall dates or title")
    if equals_candidate_contact:
        score -= 40
        reasons.append("-40 reference contact matches the candidate")
    if reference_ring:
        score -= 30
        reasons.append("-30 reference contact is used across candidates")
    if identity_mismatch:
        score -= 40
        reasons.append("-40 identity does not match the candidate's listing")
    for question_id in unanswered:
        score -= UNANSWERED_POINTS
        reasons.append(f"-{UNANSWERED_POINTS} required question not answered: {question_id}")

    bounded = max(0, min(100, score))
    level = level_for(bounded, high_min, medium_min)
    if identity_mismatch and level != "low":
        # Someone other than the listed reference may have answered; nothing they said can be trusted above low.
        level = "low"
        reasons.append("source level capped at low: identity does not match the listing")
    return SourceScore(
        score=bounded,
        level=level,
        reasons=reasons,
        dates_overlap=overlap,
        title_match=title,
        title_status=title_status,
        achievable=MAX_POINTS - (TITLE_POINTS if title_status == "not_applicable" else 0),
    )


def score_signal(
    *,
    red_flags: list[str] | None,
    would_rehire: str | None,
    mostly_generic: bool,
) -> tuple[str, list[str]]:
    flags = set(red_flags or [])
    concerning = flags & {"patient_safety", "termination", "reliability"}
    reasons: list[str] = []
    if concerning or would_rehire == "no":
        if "patient_safety" in concerning:
            reasons.append("patient-safety concern")
        if "termination" in concerning:
            reasons.append("termination")
        if "reliability" in concerning:
            reasons.append("reliability concern")
        if would_rehire == "no":
            reasons.append("would not rehire")
        return "concerning", reasons
    if would_rehire in {"hesitant", "unknown"} or mostly_generic:
        if would_rehire == "hesitant":
            reasons.append("hesitant on rehire")
        if would_rehire == "unknown":
            reasons.append("rehire not answered")
        if mostly_generic:
            reasons.append("answers stayed generic")
        return "mixed", reasons
    reasons.append("no red flag, and they would rehire")
    return "positive", reasons


def rollup(levels: list[str], signals: list[str], mixed_result: str = "clear") -> tuple[str, str, str]:
    if not levels or not signals:
        raise ValueError("rollup needs at least one reference")
    source = min(levels, key=lambda item: LEVEL_RANK[item])
    signal = min(signals, key=lambda item: SIGNAL_RANK[item])
    review = "low" in levels or "concerning" in signals or (signal == "mixed" and mixed_result == "review")
    recommendation = "review" if review else "clear"
    return source, signal, recommendation
