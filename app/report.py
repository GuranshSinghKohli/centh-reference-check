"""Evidence-linked report. A finding without a transcript quote is dropped."""

from __future__ import annotations

import os
import re
from difflib import SequenceMatcher

from app.guardrail import scrub_plain
from app.display import display_text
from app.names import foreign_names
from app.models import Candidate
from app.scoring import rollup

MAX_NARRATIVE_SENTENCES = 5
MAX_CITED_FINDINGS = 3
SCORE_WORDS = ("recommend", "confidence", "signal")


QUOTE_MATCH = 0.8
MIN_QUOTE_WORDS = 4


FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm"}
NUMBER_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}


def _quote_words(text: str) -> list[str]:
    """Words compared for quote matching: case, punctuation, apostrophes and fillers dropped; the transcriber's
    "20 24" read as 2024, spelled-out letters ("c h r i s") as one word, and "two" the same as "2"."""
    words = [NUMBER_WORDS.get(word, word) for word in re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("’", "")) if word not in FILLERS]
    merged: list[str] = []
    letters: list[str] = []
    for word in words + [""]:
        if len(word) == 1 and word.isalpha():
            letters.append(word)
            continue
        merged.extend(["".join(letters)] if len(letters) >= 3 else letters)
        letters = []
        if word and merged and len(word) == 2 and word.isdigit() and merged[-1] in {"19", "20"}:
            merged[-1] += word
        elif word:
            merged.append(word)
    return merged


def locate_quote(quote: str | None, transcript: list[dict]) -> str | None:
    """The transcript words a quote stands for.

    The model often tidies the transcriber's garble or joins two lines, so a quote counts when most of its words
    appear in order in one to three consecutive lines the reference spoke.
    """
    text, ratio = quote_match(quote, transcript)
    return text if text is not None and ratio >= QUOTE_MATCH else None


def quote_match(quote: str | None, transcript: list[dict]) -> tuple[str | None, float]:
    """The first window of reference lines that carries the quote, or the closest one, with the share of quote words matched."""
    if not quote or not quote.strip() or quote.strip() == "[redacted]":
        return None, 0.0
    # Only the reference's own words are evidence: never the agent's question read back.
    said = [line.get("text") or "" for line in transcript if line.get("speaker") == "reference" and (line.get("text") or "").strip()]
    wanted = _quote_words(quote)
    normalized = " ".join(wanted)
    lines = [" ".join(_quote_words(text)) for text in said]
    # A short quote ("Absolutely.") is evidence only as a whole answer, not as two words lifted from one.
    if normalized and normalized in lines:
        return quote.strip(), 1.0
    if len(wanted) < MIN_QUOTE_WORDS:
        return None, 0.0
    if quote.strip().lower() in "\n".join(said).lower() or any(f" {normalized} " in f" {line} " for line in lines):
        return quote.strip(), 1.0
    runs: list[list[str]] = [[]]
    for line in transcript:
        if line.get("speaker") == "reference" and (line.get("text") or "").strip():
            runs[-1].append(line["text"].strip())
        elif runs[-1]:
            runs.append([])
    best: tuple[str | None, float] = (None, 0.0)
    for size in (1, 2, 3):
        for run in runs:
            for start in range(len(run) - size + 1):
                text = " ".join(run[start : start + size])
                blocks = SequenceMatcher(None, wanted, _quote_words(text), autojunk=False).get_matching_blocks()
                ratio = sum(block.size for block in blocks) / len(wanted)
                if ratio >= QUOTE_MATCH:
                    return text, ratio
                if ratio > best[1]:
                    best = (text, ratio)
    return best


def quote_in_transcript(quote: str | None, transcript: list[dict]) -> bool:
    return locate_quote(quote, transcript) is not None


def keep_findings(findings: list[dict], transcript: list[dict]) -> list[dict]:
    kept = []
    for finding in findings:
        if finding.get("t_seconds") is None:
            continue
        quote = locate_quote(finding.get("quote"), transcript)
        if quote is None:
            continue
        if any(existing["quote"].lower() == quote.lower() for existing in kept):
            continue
        kept.append(
            {
                "claim": finding.get("claim") or "",
                "quote": quote,
                "t_seconds": float(finding["t_seconds"]),
                "sentiment": finding.get("sentiment") or "neutral",
            }
        )
    return kept


def draft_narrative(candidate: Candidate, report: dict, allowed_names=()) -> str:
    """The model's draft is kept only if it names the candidate from records and no one we cannot vouch for."""
    full_name = f"{candidate.first_name} {candidate.last_name}"
    allowed = {full_name, candidate.candidate_id, *allowed_names}
    packet = _packet(candidate, report)
    if os.getenv("OPENAI_API_KEY"):
        from app.llm import draft_narrative_llm

        try:
            text = draft_narrative_llm(packet)
            cleaned = first_sentences(display_text(scrub_plain(text)) or "")
            if (
                cleaned
                and cleaned != "[redacted]"
                and full_name in cleaned
                and not foreign_names(cleaned, allowed)
                and grounded(cleaned, report.get("findings") or [], allowed)
            ):
                return cleaned
        except Exception:
            pass
    return first_sentences(_local_narrative(candidate, report))


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]


def first_sentences(text: str, limit: int = MAX_NARRATIVE_SENTENCES) -> str:
    return " ".join(_sentences(text)[:limit])


def _content_words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z]+", text.lower()) if len(word) > 3}


def grounded(text: str, findings: list[dict], names=()) -> bool:
    """Every sentence states the scores or restates a quoted finding's claim (most of its words appear in one claim)."""
    name_words = set().union(*(_content_words(name) for name in names)) if names else set()
    claims = [_content_words(finding.get("claim") or "") for finding in findings]
    for sentence in _sentences(text):
        if any(word in sentence.lower() for word in SCORE_WORDS):
            continue
        words = _content_words(sentence) - name_words
        if words and max((len(words & claim) / len(words) for claim in claims), default=0) < 0.5:
            return False
    return True


def _clock(seconds: float) -> str:
    whole = int(seconds or 0)
    return f"{whole // 60:02d}:{whole % 60:02d}"


def _cited(finding: dict) -> str:
    claim = (_sentences(finding.get("claim") or "") or [""])[0].rstrip(".!? ")
    who = finding.get("ref_name") or "A reference"
    return f"{who} at {_clock(finding.get('t_seconds'))}: {claim[:1].lower()}{claim[1:]}."


def _packet(candidate: Candidate, report: dict) -> str:
    lines = [
        f"Candidate: {candidate.first_name} {candidate.last_name}",
        f"Candidate id: {candidate.candidate_id}",
        f"Recommendation: {report['overall_recommendation']}",
        f"Source confidence: {report['source_confidence']}",
        f"Candidate signal: {report['candidate_signal']}",
    ]
    for row in report.get("references") or []:
        org = f" at {row['organization']}" if row.get("organization") else ""
        lines.append(f"Reference: {row['name']}{org}")
    for finding in report.get("findings") or []:
        lines.append(f"- {finding['claim']} (at {finding['t_seconds']}s)")
    if report.get("signal_rule"):
        lines.append(f"Client rule: {report['signal_rule']}")
    return "\n".join(lines)


def _local_narrative(candidate: Candidate, report: dict) -> str:
    name = f"{candidate.first_name} {candidate.last_name}"
    rec = report["overall_recommendation"]
    source = report["source_confidence"]
    signal = report["candidate_signal"]
    reasons = report.get("reasons") or []
    scores = f"Source confidence is {source} and the candidate signal is {signal}, each from the weakest reference"
    bits = [
        f"{name} ({candidate.candidate_id}) finished reference checks with a {rec} recommendation.",
        scores + (f"; to review: {'; '.join(reasons)}." if reasons else "."),
    ]
    if report.get("signal_rule"):
        bits.append(report["signal_rule"])
    findings = (report.get("findings") or [])[:MAX_CITED_FINDINGS]
    bits.extend(_cited(finding) for finding in findings)
    if not findings:
        # A concern without a quote is not stated; a clean call is not an evidence failure.
        concerned = signal == "concerning" or any("concerning signal" in reason for reason in reasons)
        bits.append("No concern was backed by a transcript quote." if concerned else "No concerns were raised.")
    return " ".join(bits)


def recommendation_reasons(reference_rows: list[dict]) -> list[str]:
    reasons = []
    for row in reference_rows:
        spelled = [
            f"spelled {row[spelled_key]}, listed as {row[listed_key] or 'nothing'}"
            for status_key, spelled_key, listed_key in (("name_status", "spelled_name", "name"), ("organization_status", "spelled_organization", "organization"))
            if row.get(status_key) == "mismatch"
        ]
        if spelled:
            reasons.append(f"{row['name']}'s identity does not match the candidate's listing ({'; '.join(spelled)})")
        if row.get("reference_ring"):
            reasons.append(f"{row['name']}'s phone or email is also used by another candidate's reference")
        if row["source_level"] == "low":
            reasons.append(f"{row['name']} is a low-confidence source")
        if row["candidate_signal"] == "concerning":
            detail = ", ".join(row.get("signal_reasons") or [])
            reasons.append(f"{row['name']} gave a concerning signal" + (f" ({detail})" if detail else ""))
    return reasons


def signal_rule(reference_rows: list[dict], client_name: str, mixed_result: str) -> str:
    """Which client rule decided a mixed signal, so a Clear next to 'mixed' is never a mystery."""
    mixed = [row for row in reference_rows if row["candidate_signal"] == "mixed"]
    if not mixed:
        return ""
    who = "; ".join(
        f"{row['name']} gave a mixed signal" + (f" ({', '.join(row.get('signal_reasons') or [])})" if row.get("signal_reasons") else "")
        for row in mixed
    )
    rule = f"{client_name} sends a mixed signal to review" if mixed_result == "review" else f"{client_name} clears a mixed signal when nothing else needs review"
    return f"{who}. {rule}."


def apply_rollup(levels: list[str], signals: list[str], mixed_result: str = "clear") -> tuple[str, str, str]:
    return rollup(levels, signals, mixed_result)
