"""SQLite storage. Plain sqlite3 so every query is visible and easy to explain in the demo."""
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone

DB_PATH = os.environ.get("REFCHECK_DB", os.path.join(os.path.dirname(__file__), "..", "refcheck.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates (
    candidate_id   TEXT PRIMARY KEY,          -- always key on ID: two different Alex Morgans exist
    first_name     TEXT,
    last_name      TEXT,
    email          TEXT,
    phone          TEXT,
    role           TEXT,
    hiring_stage   TEXT,
    time_zone      TEXT,
    import_issues  TEXT DEFAULT '[]',         -- JSON list of data-quality flags found on import
    imported_at    TEXT
);

CREATE TABLE IF NOT EXISTS checks (
    check_id       TEXT PRIMARY KEY,
    candidate_id   TEXT NOT NULL REFERENCES candidates(candidate_id),
    client_id      TEXT NOT NULL,
    state          TEXT NOT NULL,
    state_reason   TEXT,
    flags          TEXT DEFAULT '[]',         -- JSON list of things a human should look at
    collect_attempts INTEGER DEFAULT 0,
    report         TEXT,                      -- JSON, filled at the end
    created_at     TEXT,
    updated_at     TEXT
);

CREATE TABLE IF NOT EXISTS refs (
    ref_id         TEXT PRIMARY KEY,
    check_id       TEXT NOT NULL REFERENCES checks(check_id),
    name           TEXT,
    phone          TEXT,
    email          TEXT,
    relationship   TEXT,
    is_supervisor  INTEGER DEFAULT 0,
    organization   TEXT,
    worked_from    INTEGER,
    worked_to      INTEGER,
    time_zone      TEXT,
    status         TEXT DEFAULT 'collected',  -- collected -> contacted -> scheduled -> called -> done / failed
    scheduled_at   TEXT,
    contact_attempts INTEGER DEFAULT 0,
    call_attempts  INTEGER DEFAULT 0,
    notes          TEXT DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS messages (
    message_id     TEXT PRIMARY KEY,
    check_id       TEXT,
    party          TEXT,                      -- 'candidate' or a ref_id
    direction      TEXT,                      -- outbound / inbound
    channel        TEXT,                      -- sms / email / simulated
    address        TEXT,                      -- where it actually went (after test override)
    intended_address TEXT,                    -- where it would go in production
    body           TEXT,
    created_at     TEXT
);

CREATE TABLE IF NOT EXISTS events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    check_id       TEXT,
    type           TEXT,
    payload        TEXT,
    created_at     TEXT
);

CREATE TABLE IF NOT EXISTS ats_outbox (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    check_id       TEXT,
    client_id      TEXT,
    event          TEXT,
    payload        TEXT,
    delivered      INTEGER DEFAULT 0,
    attempts       INTEGER DEFAULT 0,
    last_error     TEXT,
    created_at     TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(reset: bool = False) -> None:
    if reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    with connect() as conn:
        conn.executescript(SCHEMA)


def row_to_dict(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for key in ("import_issues", "flags", "notes", "report", "payload"):
        if key in d and isinstance(d[key], str):
            try:
                d[key] = json.loads(d[key])
            except json.JSONDecodeError:
                pass
    return d


def log_event(conn: sqlite3.Connection, check_id: str | None, type_: str, payload: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO events (check_id, type, payload, created_at) VALUES (?, ?, ?, ?)",
        (check_id, type_, json.dumps(payload or {}), now_iso()),
    )
