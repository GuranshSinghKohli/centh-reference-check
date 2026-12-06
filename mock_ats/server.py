"""Small ATS stand-in. It only stores what the engine posts and shows the list."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

ROOT = Path(__file__).resolve().parent.parent

app = FastAPI(title="Mock ATS")


def _store() -> Path:
    return Path(os.getenv("MOCK_ATS_STORE") or ROOT / "data" / "ats_updates.json")


def _load() -> list[dict]:
    """Rows are {received_at, payload}; rows saved before receipt times were recorded are bare payloads."""
    store = _store()
    if not store.exists():
        return []
    rows = json.loads(store.read_text())
    return [row if set(row) == {"received_at", "payload"} else {"received_at": None, "payload": row} for row in rows]


def _save(rows: list[dict]) -> None:
    store = _store()
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(rows, indent=2))


@app.post("/updates")
async def updates(request: Request) -> dict:
    payload = await request.json()
    rows = _load()
    rows.append({"received_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "payload": payload})
    _save(rows)
    return {"ok": True, "received": len(rows)}


@app.post("/ats/clear", response_model=None)
async def clear(request: Request) -> dict | RedirectResponse:
    cleared = len(_load())
    _save([])
    form = await request.form() if "form" in request.headers.get("content-type", "") else {}
    if form.get("next") == "/":
        return RedirectResponse("/", status_code=303)
    return {"ok": True, "cleared": cleared}


def _dashboard() -> str:
    origin = (os.getenv("FRONTEND_ORIGIN") or "").split(",")[0].strip()
    return (os.getenv("DASHBOARD_URL") or origin or "http://localhost:3000").rstrip("/")


def _summary(payload: dict) -> dict:
    """One shape for Bullhorn and VMS payloads, so a card reads the same for either system."""
    if payload.get("vendor"):
        check = (payload.get("compliance") or {}).get("referenceCheck") or {}
        return {
            "system": "VMS",
            "candidate_id": payload.get("workerId"),
            "name": payload.get("workerName"),
            "recommendation": check.get("recommendation"),
            "source": check.get("sourceConfidence"),
            "signal": check.get("candidateSignal"),
            "check_id": check.get("checkId"),
        }
    name = " ".join(part for part in (payload.get("firstName"), payload.get("lastName")) if part)
    return {
        "system": "Bullhorn" if payload.get("entity") else "Update",
        "candidate_id": payload.get("id"),
        "name": name or None,
        "recommendation": payload.get("customText1"),
        "source": payload.get("customText2"),
        "signal": payload.get("customText3"),
        "check_id": payload.get("checkId"),
    }


TONES = {
    "clear": "good", "high": "good", "positive": "good",
    "review": "warn", "low": "warn", "concerning": "bad",
}


def _badge(label: str, value: str | None) -> str:
    tone = TONES.get((value or "").lower(), "plain")
    return f'<span class="badge {tone}">{label}: {escape(value or "none")}</span>'


def _received(value: str | None) -> str:
    if not value:
        return '<span class="when">Received before times were recorded</span>'
    moment = datetime.fromisoformat(value).astimezone(timezone.utc)
    return f'<time class="when" datetime="{escape(value)}">{moment:%b %-d, %Y, %H:%M} UTC</time>'


def _known_names(rows: list[dict]) -> dict[str, str]:
    """Older updates carried no name; another update for the same candidate usually has it."""
    names: dict[str, str] = {}
    for row in rows:
        info = _summary(row["payload"])
        if info["candidate_id"] and info["name"]:
            names.setdefault(info["candidate_id"], info["name"])
    return names


def _card(row: dict, names: dict[str, str] | None = None) -> str:
    payload = row["payload"]
    info = _summary(payload)
    name = info["name"] or (names or {}).get(info["candidate_id"] or "")
    candidate_id = escape(info["candidate_id"] or "No candidate ID")
    heading = f"{escape(name)} · {candidate_id}" if name else candidate_id
    event = escape(str(payload.get("event") or "").replace("_", " ").capitalize() or "No event")
    status = escape(payload.get("status") or payload.get("assignmentStatus") or "")
    comments = str(payload.get("comments") or "")
    if re.fullmatch(r"[a-z]+(_[a-z]+)+", comments):
        comments = comments.replace("_", " ").capitalize()
    check_id = info["check_id"]
    check = (
        f'<a href="{escape(_dashboard())}/checks/{escape(check_id)}">Open {escape(check_id)} in the dashboard</a>'
        if check_id
        else "<span>No check ID</span>"
    )
    return f"""<article class="card">
  <div class="top">
    <h2>{heading}</h2>
    {_received(row.get("received_at"))}
  </div>
  <p class="line"><span class="system">{info["system"]}</span> {event}{f" · {status}" if status else ""}</p>
  <p class="badges">{_badge("Result", info["recommendation"])} {_badge("Source", info["source"])} {_badge("Signal", info["signal"])}</p>
  {f'<p class="comments">{escape(comments)}</p>' if comments else ""}
  <p class="check">{check}</p>
  <details>
    <summary>Raw JSON</summary>
    <pre>{escape(json.dumps(payload, indent=2))}</pre>
  </details>
</article>"""


def _matches(row: dict, query: str, names: dict[str, str]) -> bool:
    info = _summary(row["payload"])
    info["name"] = info["name"] or names.get(info["candidate_id"] or "")
    haystack = " ".join(str(info[key] or "") for key in ("candidate_id", "name", "check_id")).lower()
    return query.lower() in haystack


@app.get("/", response_class=HTMLResponse)
def index(q: str = "") -> str:
    rows = list(reversed(_load()))
    query = q.strip()
    names = _known_names(rows)
    shown = [row for row in rows if _matches(row, query, names)] if query else rows
    if shown:
        body = "\n".join(_card(row, names) for row in shown)
    elif query:
        body = f"<p class='empty'>No updates match “{escape(query)}”.</p>"
    else:
        body = "<p class='empty'>No updates yet.</p>"
    count = f"Showing {len(shown)} of {len(rows)}" if query else f"{len(rows)} update{'s' if len(rows) != 1 else ''}"
    reset = "<a href='/'>Show all</a>" if query else ""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Mock ATS</title>
  <style>
    :root {{ --paper: #f6f1e8; --ink: #1c1915; --muted: #5c564c; --line: #e2d9cc; --teal: #0f5c56; --teal-soft: #e3efec; --amber: #7a4b0c; --amber-soft: #f6e7cc; --red: #8f2a1f; --red-soft: #f6dcd7; }}
    * {{ box-sizing: border-box; }}
    ::selection {{ background: var(--teal-soft); color: var(--ink); }}
    body {{ margin: 0; font-family: "Iowan Old Style", Palatino, serif; background: var(--paper); color: var(--ink); }}
    a {{ color: var(--teal); text-underline-offset: 3px; }}
    :focus-visible {{ outline: 2px solid var(--teal); outline-offset: 2px; }}
    header {{ padding: 32px 32px 12px; max-width: 920px; }}
    h1 {{ font-weight: 500; font-size: 32px; margin: 0; }}
    p.lede {{ color: var(--muted); margin: 6px 0 20px; max-width: 65ch; }}
    .tools {{ display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: end; font-family: "Helvetica Neue", sans-serif; font-size: 14px; }}
    .tools form {{ display: flex; gap: 8px; align-items: end; margin: 0; }}
    label {{ display: grid; gap: 4px; color: var(--muted); font-size: 13px; }}
    input[type=search] {{ font: inherit; color: var(--ink); width: 18rem; padding: 7px 10px; border: 1px solid #cfc4b3; border-radius: 6px; background: white; }}
    button {{ font: inherit; padding: 7px 14px; border-radius: 6px; border: 1px solid var(--teal); background: var(--teal); color: white; cursor: pointer; }}
    button.quiet {{ background: white; color: var(--red); border-color: #d9b5ae; }}
    button:hover {{ filter: brightness(0.95); }}
    .count {{ color: var(--muted); font-variant-numeric: tabular-nums; }}
    main {{ padding: 8px 32px 56px; display: grid; gap: 14px; max-width: 920px; }}
    .card {{ background: white; border: 1px solid var(--line); border-radius: 8px; padding: 18px 20px; box-shadow: 0 1px 2px rgba(60, 45, 20, 0.06); }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 16px; align-items: baseline; }}
    h2 {{ font-size: 21px; font-weight: 500; margin: 0; }}
    .id, .when, .line, .badges, .check, summary {{ font-family: "Helvetica Neue", sans-serif; }}
    .id {{ font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; margin-left: 6px; }}
    .when {{ font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }}
    .line {{ margin: 6px 0 10px; font-size: 14px; }}
    .system {{ font-weight: 600; color: var(--teal); margin-right: 4px; }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 10px; }}
    .badge {{ font-size: 12.5px; padding: 3px 9px; border-radius: 999px; background: #efe9de; color: var(--ink); }}
    .badge.good {{ background: var(--teal-soft); color: var(--teal); }}
    .badge.warn {{ background: var(--amber-soft); color: var(--amber); }}
    .badge.bad {{ background: var(--red-soft); color: var(--red); }}
    .comments {{ margin: 0 0 10px; line-height: 1.5; max-width: 70ch; }}
    .check {{ margin: 0 0 8px; font-size: 14px; }}
    details {{ border-top: 1px solid var(--line); padding-top: 8px; }}
    summary {{ cursor: pointer; font-size: 13px; color: var(--muted); }}
    pre {{ white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; line-height: 1.45; margin: 8px 0 0; }}
    .empty {{ font-family: "Helvetica Neue", sans-serif; color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Mock ATS</h1>
    <p class="lede">Updates posted by the reference check engine, newest first. Bullhorn and VMS payloads land in the same inbox.</p>
    <div class="tools">
      <form method="get" action="/" role="search">
        <label>Filter by candidate or check<input type="search" name="q" value="{escape(query)}" placeholder="CAN-1004, Elena, CHK-E7AA"></label>
        <button type="submit">Filter</button>
      </form>
      <span class="count">{count}</span>
      {reset}
      <form method="post" action="/ats/clear" onsubmit="return confirm('Clear every update in the inbox?')">
        <input type="hidden" name="next" value="/"><button type="submit" class="quiet">Clear inbox</button>
      </form>
    </div>
  </header>
  <main>{body}</main>
</body>
</html>"""


