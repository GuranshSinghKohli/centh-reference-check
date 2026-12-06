"""Evidence-linked report. A finding without a transcript quote is dropped."""

from __future__ import annotations

import os
import re

from app.guardrail import scrub_plain
from app.display import display_text
from app.names import foreign_names
from app.models import Candidate
from app.scoring import rollup

MAX_NARRATIVE_SENTENCES = 5


def quote_in_transcript(quote: str | None, transcript: list[dict]) -> bool:
    if not quote or not quote.strip() or quote.strip() == "[redacted]":
        return False
    blob = "\n".join((line.get("text") or "") for line in transcript).lower()
    return quote.strip().lower() in blob


def keep_findings(findings: list[dict], transcript: list[dict]) -> list[dict]:
    kept = []
    for finding in findings:
        quote = (finding.get("quote") or "").strip()
        if finding.get("t_seconds") is None:
            continue
        if not quote_in_transcript(quote, transcript):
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
            if cleaned and cleaned != "[redacted]" and full_name in cleaned and not foreign_names(cleaned, allowed):
                return cleaned
        except Exception:
            pass
    return first_sentences(_local_narrative(candidate, report))


def first_sentences(text: str, limit: int = MAX_NARRATIVE_SENTENCES) -> str:
    parts = [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]
    return " ".join(parts[:limit])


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
    return "\n".join(lines)


def _local_narrative(candidate: Candidate, report: dict) -> str:
    name = f"{candidate.first_name} {candidate.last_name}"
    rec = report["overall_recommendation"]
    source = report["source_confidence"]
    signal = report["candidate_signal"]
    bits = [
        f"{name} ({candidate.candidate_id}) finished reference checks with a {rec} recommendation.",
        f"Source confidence is {source} and the candidate signal is {signal}, each from the weakest reference.",
    ]
    reasons = report.get("reasons") or []
    if reasons:
        bits.append("To review: " + "; ".join(reasons) + ".")
    count = len(report.get("findings") or [])
    if count:
        bits.append(f"The report keeps {count} findings, each tied to a transcript quote.")
    redactions = report.get("redactions") or []
    if redactions:
        categories = sorted({item["category"] for item in redactions})
        bits.append(
            f"{len(redactions)} volunteered item{'s' if len(redactions) != 1 else ''} "
            f"redacted: {', '.join(categories)}."
        )
    return " ".join(bits)


def recommendation_reasons(reference_rows: list[dict]) -> list[str]:
    reasons = []
    for row in reference_rows:
        if row["source_level"] == "low":
            reasons.append(f"{row['name']} is a low-confidence source")
        if row["candidate_signal"] == "concerning":
            detail = ", ".join(row.get("signal_reasons") or [])
            reasons.append(f"{row['name']} gave a concerning signal" + (f" ({detail})" if detail else ""))
    return reasons


def apply_rollup(levels: list[str], signals: list[str]) -> tuple[str, str, str]:
    return rollup(levels, signals)
