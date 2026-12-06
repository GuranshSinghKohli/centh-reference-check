"""Outbox delivery. Payload shape follows ats.type from the client file."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import httpx
from sqlmodel import Session, select

from app.client_config import ClientConfig
from app.models import AtsOutbox, Candidate, Check
from app.states import record_event


def ats_endpoint(config: ClientConfig) -> str:
    """MOCK_ATS_URL, when set, replaces the scheme and host of the client's endpoint, so demos and e2e post elsewhere."""
    base = (os.getenv("MOCK_ATS_URL") or "").strip().rstrip("/")
    if not base:
        return config.ats.endpoint
    return base + urlsplit(config.ats.endpoint).path


def build_payload(config: ClientConfig, check: Check, candidate: Candidate) -> dict:
    report = check.report or {}
    narrative = (report.get("narrative") or check.state_reason or "")[:1000]
    if config.ats.type == "bullhorn":
        status = (
            "Reference Check Complete"
            if check.state == "completed"
            else "Reference Check Needs Review"
        )
        return {
            "entity": "Candidate",
            "id": candidate.candidate_id,
            "firstName": candidate.first_name,
            "lastName": candidate.last_name,
            "status": status,
            "customText1": check.overall_recommendation,
            "customText2": check.source_confidence,
            "customText3": check.candidate_signal,
            "comments": narrative,
            "checkId": check.check_id,
            "event": check.state,
        }
    if config.ats.type == "vms":
        references = report.get("references") or []
        return {
            "vendor": "centh",
            "workerId": candidate.candidate_id,
            "workerName": f"{candidate.first_name} {candidate.last_name}".strip(),
            "assignmentStatus": (
                "references_complete" if check.state == "completed" else "references_needs_review"
            ),
            "compliance": {
                "referenceCheck": {
                    "recommendation": check.overall_recommendation,
                    "sourceConfidence": check.source_confidence,
                    "candidateSignal": check.candidate_signal,
                    "supervisorConfirmed": any(row.get("supervisor_confirmed") for row in references),
                    "checkId": check.check_id,
                }
            },
            "comments": narrative,
            "event": check.state,
        }
    raise ValueError(f"Unsupported ATS type {config.ats.type}")


def enqueue(session: Session, check: Check, config: ClientConfig) -> AtsOutbox | None:
    if check.state not in config.ats.send_on:
        return None
    candidate = session.get(Candidate, check.candidate_id)
    if candidate is None:
        return None
    payload = build_payload(config, check, candidate)
    earlier = session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check.check_id, AtsOutbox.event == check.state)).first()
    if earlier is not None:
        payload["update"] = True
    row = AtsOutbox(
        check_id=check.check_id,
        client_id=check.client_id,
        event=check.state,
        payload=payload,
        delivered=False,
        attempts=0,
    )
    session.add(row)
    session.flush()
    deliver(session, row, ats_endpoint(config))
    record_event(session, check.check_id, "ats_enqueued", {"event": check.state, "delivered": row.delivered})
    return row


def deliver(session: Session, row: AtsOutbox, endpoint: str) -> None:
    try:
        response = httpx.post(endpoint, json=row.payload, timeout=5)
        response.raise_for_status()
    except Exception as exc:
        row.delivered = False
        row.attempts += 1
        row.last_error = str(exc)[:300]
    else:
        row.delivered = True
        row.attempts += 1
        row.last_error = None
        record_event(session, row.check_id, "ats_delivered", {"id": row.id, "event": row.event})
    session.add(row)


def retry_pending(session: Session, endpoint_for) -> None:
    rows = session.exec(select(AtsOutbox).where(AtsOutbox.delivered == False)).all()  # noqa: E712
    for row in rows:
        if row.attempts >= 5:
            continue
        deliver(session, row, endpoint_for(row.client_id))
