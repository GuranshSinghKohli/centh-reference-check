"""Small ATS stand-in. It only stores what the engine posts and shows the list."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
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


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    rows = _load()
    items = []
    for row in reversed(rows):
        payload = row["payload"]
        pretty = json.dumps(payload, indent=2)
        label = payload.get("id") or payload.get("workerId") or "update"
        event = payload.get("event") or ""
        kind = "Bullhorn" if payload.get("entity") else "VMS" if payload.get("vendor") else "Update"
        items.append(
            f"<article><p class='meta'>{kind} · {label} · {event}</p><pre>{_escape(pretty)}</pre></article>"
        )
    body = "\n".join(items) or "<p class='empty'>No updates yet.</p>"
    clear_form = (
        "<form method='post' action=\"/ats/clear\" onsubmit=\"return confirm('Clear every update in the inbox?')\">"
        "<input type='hidden' name='next' value='/'><button type='submit'>Clear inbox</button></form>"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Mock ATS</title>
  <style>
    body {{ margin: 0; font-family: "Iowan Old Style", Palatino, serif; background: #f6f1e8; color: #1c1915; }}
    header {{ padding: 28px 32px 8px; }}
    h1 {{ font-weight: 500; font-size: 32px; margin: 0; }}
    p.lede {{ color: #5c564c; }}
    main {{ padding: 8px 32px 48px; display: grid; gap: 16px; }}
    article {{ background: white; border: 1px solid #e2d9cc; padding: 16px 18px; }}
    .meta {{ font-family: "Helvetica Neue", sans-serif; font-size: 13px; letter-spacing: .04em; text-transform: uppercase; color: #0f5c56; margin: 0 0 8px; }}
    pre {{ white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; line-height: 1.45; margin: 0; }}
    .empty {{ font-family: "Helvetica Neue", sans-serif; }}
  </style>
</head>
<body>
  <header>
    <h1>Mock ATS</h1>
    <p class="lede">Updates posted by the reference check engine. Bullhorn and VMS payloads land in the same inbox.</p>
    {clear_form}
  </header>
  <main>{body}</main>
</body>
</html>"""


def _escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
