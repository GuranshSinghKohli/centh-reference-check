"""Small outbound ATS/VMS integration.

Design: every event that the client's config wants (ats.send_on) is written to an outbox table
first, then delivered. If the ATS is down, nothing is lost; deliver_pending() retries later.
Each ATS type gets its own payload mapper, so a new client's system = one new mapper.
"""
import json

import httpx

from .client_config import ClientConfig
from .db import connect, now_iso


def _bullhorn_payload(event: str, check: dict, candidate: dict, data: dict) -> dict:
    status_map = {
        "check_started": "Reference Check - In Progress",
        "references_collected": "Reference Check - References Received",
        "check_completed": "Reference Check - Complete",
        "check_failed": "Reference Check - Unable to Complete",
        "check_cancelled": "Reference Check - Cancelled",
    }
    return {
        "entity": "Placement",
        "candidateId": candidate["candidate_id"],
        "externalCheckId": check["check_id"],
        "status": status_map.get(event, event),
        "note": data.get("note"),
        "customText1": data.get("confidence"),
        "updatedAt": now_iso(),
    }


def _vms_payload(event: str, check: dict, candidate: dict, data: dict) -> dict:
    return {
        "worker": {"external_id": candidate["candidate_id"],
                   "name": f"{candidate['first_name']} {candidate['last_name']}"},
        "requirement": "REFERENCE_CHECK",
        "result": {"check_completed": "CLEARED" if data.get("confidence") == "high" else "REVIEW",
                   "check_failed": "INCOMPLETE",
                   "check_cancelled": "CANCELLED"}.get(event, "PENDING"),
        "confidence": data.get("confidence"),
        "summary": data.get("note"),
        "vendor_reference": check["check_id"],
        "timestamp": now_iso(),
    }


MAPPERS = {"bullhorn_mock": _bullhorn_payload, "vms_mock": _vms_payload}


def queue_event(conn, client: ClientConfig, check: dict, candidate: dict, event: str, data: dict | None = None):
    if event not in client.ats.send_on:
        return
    payload = MAPPERS[client.ats.type](event, check, candidate, data or {})
    conn.execute(
        "INSERT INTO ats_outbox (check_id, client_id, event, payload, created_at) VALUES (?,?,?,?,?)",
        (check["check_id"], client.client_id, event,
         json.dumps({"ats_type": client.ats.type, "endpoint": client.ats.endpoint, "body": payload}), now_iso()),
    )


def deliver_pending() -> dict:
    sent, failed = 0, 0
    with connect() as conn:
        rows = conn.execute("SELECT * FROM ats_outbox WHERE delivered = 0 ORDER BY id").fetchall()
        for row in rows:
            item = json.loads(row["payload"])
            try:
                r = httpx.post(item["endpoint"], json={"ats_type": item["ats_type"], "event": row["event"],
                                                       "body": item["body"]}, timeout=5)
                r.raise_for_status()
                conn.execute("UPDATE ats_outbox SET delivered=1, attempts=attempts+1 WHERE id=?", (row["id"],))
                sent += 1
            except Exception as exc:
                conn.execute("UPDATE ats_outbox SET attempts=attempts+1, last_error=? WHERE id=?",
                             (str(exc)[:300], row["id"]))
                failed += 1
    return {"sent": sent, "failed": failed}
