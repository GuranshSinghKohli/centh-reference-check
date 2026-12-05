"""Import the candidate export and flag data problems instead of silently trusting it."""
import json
import re
from collections import Counter

import openpyxl

from .db import connect, log_event, now_iso

EXPECTED_COLUMNS = [
    "candidate_id", "first_name", "last_name", "primary_email",
    "primary_phone", "role", "hiring_stage", "time_zone",
]

PHONE_RE = re.compile(r"^\+?[\d\s().-]{7,}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def import_workbook(path: str) -> dict:
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    header = [str(h).strip() if h else "" for h in rows[0]]
    missing_cols = [c for c in EXPECTED_COLUMNS if c not in header]
    if missing_cols:
        raise ValueError(f"Workbook is missing columns: {missing_cols}")
    idx = {name: header.index(name) for name in EXPECTED_COLUMNS}

    records = []
    for raw in rows[1:]:
        if raw is None or all(v is None for v in raw):
            continue
        rec = {col: _clean(raw[i]) for col, i in idx.items()}
        if not rec["candidate_id"]:
            continue
        records.append(rec)

    # Same full name on different IDs is legal but dangerous: anything matched by name could
    # message the wrong person. Flag it so nothing downstream ever keys on name.
    name_counts = Counter(f"{r['first_name']} {r['last_name']}".lower() for r in records)

    summary = {"imported": 0, "with_issues": 0, "issues": {}}
    with connect() as conn:
        for rec in records:
            issues = []
            if not rec["primary_email"]:
                issues.append("missing_email")
            elif not EMAIL_RE.match(rec["primary_email"]):
                issues.append("invalid_email")
            if not rec["primary_phone"]:
                issues.append("missing_phone")
            elif not PHONE_RE.match(rec["primary_phone"]):
                issues.append("invalid_phone")
            if not rec["time_zone"]:
                issues.append("missing_time_zone")
            if name_counts[f"{rec['first_name']} {rec['last_name']}".lower()] > 1:
                issues.append("duplicate_name")
            if rec["hiring_stage"] != "Selected":
                issues.append(f"stage_{(rec['hiring_stage'] or 'unknown').lower()}")

            conn.execute(
                """INSERT INTO candidates (candidate_id, first_name, last_name, email, phone, role,
                       hiring_stage, time_zone, import_issues, imported_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(candidate_id) DO UPDATE SET
                       first_name=excluded.first_name, last_name=excluded.last_name,
                       email=excluded.email, phone=excluded.phone, role=excluded.role,
                       hiring_stage=excluded.hiring_stage, time_zone=excluded.time_zone,
                       import_issues=excluded.import_issues, imported_at=excluded.imported_at""",
                (rec["candidate_id"], rec["first_name"], rec["last_name"], rec["primary_email"],
                 rec["primary_phone"], rec["role"], rec["hiring_stage"], rec["time_zone"],
                 json.dumps(issues), now_iso()),
            )
            summary["imported"] += 1
            if issues:
                summary["with_issues"] += 1
                summary["issues"][rec["candidate_id"]] = issues
        log_event(conn, None, "candidates_imported",
                  {"count": summary["imported"], "with_issues": summary["with_issues"]})
    return summary
