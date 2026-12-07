"""Re-score a live check in memory and show every step, without touching the live database.

  python scripts/debug_rescore.py CHK-87A69062

data/live-vapi.db is opened read-only (sqlite mode=ro) and copied into an in-memory database; the real rescore_check
runs on that copy with the real OpenAI extraction. The ATS POST is stubbed, nothing is sent, and the copy is thrown away.
Needs OPENAI_API_KEY in .env. Secrets are never printed.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")
LIVE = ROOT / "data" / "live-vapi.db"


def _memory_copy() -> sqlite3.Connection:
    source = sqlite3.connect(f"file:{LIVE}?mode=ro", uri=True)
    memory = sqlite3.connect(":memory:", check_same_thread=False)
    source.backup(memory)
    source.close()
    return memory


def _section(title: str) -> None:
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")


def _lines(transcript: list[dict], field: str) -> None:
    keys = sorted({key for line in transcript for key in line})
    print(f"  from {field}; {len(transcript)} lines; keys {keys}")
    for line in transcript:
        print(f"  {line.get('t_seconds', 0):7.2f}  {line.get('speaker', '?'):9}  {line.get('text')}")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    check_id = sys.argv[1]
    if not os.getenv("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set; extraction cannot run.")
        return 2

    from metaphone import doublemetaphone
    from sqlalchemy.pool import StaticPool
    from sqlmodel import create_engine, select

    from app import db, llm
    from app.client_config import load_client
    from app.examples import detect_examples
    from app.models import CallAttempt, Candidate, Check, Event, Reference, ReferenceAssessment
    from app.report import QUOTE_MATCH, quote_match
    from app.scoring import PENALTIES, RULES, score_breakdown
    from app.supervision import supervision_said
    from app.voice.spelling import ASK_SAY_NAME, GREETING, _replies, _spoken_words, verify_identity
    from app import workflow

    memory = _memory_copy()
    db.engine = create_engine("sqlite://", creator=lambda: memory, poolclass=StaticPool)
    posts: list[dict] = []

    class _Ok:
        def raise_for_status(self):
            return None

    import app.ats

    app.ats.httpx.post = lambda endpoint, json=None, **kwargs: posts.append({"endpoint": endpoint, "json": json}) or _Ok()

    real_extract = llm.extract_interview_llm
    extractions: dict[str, tuple[list[dict], llm.InterviewExtract]] = {}

    def extract(transcript, ids):
        result = real_extract(transcript, ids)
        who = next((line["text"] for line in transcript if line.get("speaker") == "agent"), "")
        extractions[who] = (transcript, result)
        return result

    llm.extract_interview_llm = extract

    with db.get_session() as session:
        check = session.get(Check, check_id)
        if check is None:
            print(f"No check {check_id} in {LIVE}")
            return 1
        config = load_client(check.client_id)
        refs = session.exec(select(Reference).where(Reference.check_id == check_id).order_by(Reference.name)).all()
        _section(f"{check_id}: {check.state} ({check.state_reason}); {check.source_confidence} / {check.candidate_signal} / {check.overall_recommendation}")
        rescored = session.exec(select(Event).where(Event.check_id == check_id, Event.type == "rescored_by_operator")).all()
        print(f"  rescored_by_operator events in the live database: {len(rescored)}")
        for ref in refs:
            attempt = session.exec(
                select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id, CallAttempt.status == "completed").order_by(CallAttempt.id.desc())
            ).first()
            if attempt is None:
                continue
            _section(f"{ref.name} ({ref.ref_id}): stored, before the re-score")
            _lines(attempt.transcript or [], "call_attempts.transcript (scrubbed when the call ended)")
            stored = attempt.structured_answers or {}
            print("\n  cached extraction (call_attempts.structured_answers):")
            print("   ", json.dumps({key: stored.get(key) for key in ("would_rehire", "answers", "identity", "findings", "source_score")}, indent=None)[:1200])
            assessment = session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == ref.ref_id).order_by(ReferenceAssessment.id.desc())).first()
            if assessment:
                print(f"  stored assessment: source {assessment.source_score} ({assessment.source_level}); reasons {assessment.source_reasons}")
            source = getattr(workflow, "rescore_transcript", None)
            if source:
                transcript, origin = source(session, ref)
                print(f"\n  the re-score will read: {origin}")
                if transcript != (attempt.transcript or []):
                    _lines(transcript, origin)
            else:
                print("\n  the re-score will read: call_attempts.transcript (stored, scrubbed)")

        _section("Running rescore_check on the in-memory copy")
        try:
            after = workflow.rescore_check(session, check_id)
            print(f"  OK: {after}")
        except Exception as exc:  # noqa: BLE001
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            return 1
        print(f"  extraction calls made: {len(extractions)} (one per reference means the cached result was not reused)")
        print(f"  ATS payloads built (stubbed, not sent): {len(posts)}; update marker {[p['json'].get('update') for p in posts]}")

        session.expire_all()
        for ref in refs:
            transcript, extract_result = next(((t, e) for who, (t, e) in extractions.items() if ref.name in who), (None, None))
            if extract_result is None:
                continue
            attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id, CallAttempt.status == "completed").order_by(CallAttempt.id.desc())).first()
            assessment = session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == ref.ref_id).order_by(ReferenceAssessment.id.desc())).first()
            _section(f"{ref.name}: after the re-score")
            print("  extraction JSON:")
            print("   ", extract_result.model_dump_json(indent=None)[:3000])
            print(f"\n  score rows (source {assessment.source_score}/{assessment.source_achievable}, {assessment.source_level}):")
            texts = {rule_id: text for rule_id, _, _, text in RULES + PENALTIES} | {"title": "title"}
            for row in score_breakdown(assessment.source_reasons):
                reason = next((r for r in assessment.source_reasons if texts[row["id"]] in r.lower()), row.get("note") or "not earned: no reason recorded")
                print(f"    {row['id']:14} {row['earned']:>4}/{row['possible']:<3} {row['status']:15} {reason}")
            candidate = session.get(Candidate, session.get(Check, check_id).candidate_id)
            said = supervision_said(transcript, f"{candidate.first_name} {candidate.last_name}")
            print(f"\n  supervisor: transcript says {said}; model says {extract_result.supervisor_confirmed}; credited {attempt.supervisor_confirmed}")
            identity = verify_identity(transcript, reference_name=ref.name, organization=ref.organization)
            heard = _replies(transcript, ASK_SAY_NAME) + _replies(transcript, GREETING, first_only=True)
            print(f"\n  name: expected {ref.name!r}; heard {heard}")
            for part in ref.name.split():
                print(f"    listed {part!r:10} metaphone {doublemetaphone(part.lower())}")
            for word in sorted({w for text in heard for w in _spoken_words(text)}):
                print(f"    heard  {word!r:10} metaphone {doublemetaphone(word)}")
            print(f"    identity: {json.dumps(identity)}")
            print(f"\n  quotes (threshold {QUOTE_MATCH}):")
            for kind, items in (("finding", [(f.quote, f.claim) for f in extract_result.findings]), ("example", [(e.quote, "") for e in extract_result.concrete_examples])):
                for quote, claim in items:
                    text, ratio = quote_match(quote, transcript)
                    verdict = "LINKED" if text and ratio >= QUOTE_MATCH else "DROPPED"
                    print(f"    {kind:8} {verdict:8} ratio {ratio:.2f}  quote {quote!r}" + (f"  claim {claim!r}" if claim else ""))
                    if text and verdict == "DROPPED":
                        print(f"             closest line {text!r}")
            print(f"  examples the transcript tells: {[item['quote'] for item in detect_examples(transcript)]}")
            print(f"  findings kept on the report: {len(assessment.findings or [])}")
        check = session.get(Check, check_id)
        print(f"\nAfter: {check.source_confidence} source, {check.candidate_signal} signal, {check.overall_recommendation}. The live database was not changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
