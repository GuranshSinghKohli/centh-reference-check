"""Small ATS stand-in. It only stores what the engine posts and shows the list."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "data" / "ats_updates.json"

app = FastAPI(title="Mock ATS")


def _load() -> list[dict]:
    if not STORE.exists():
        return []
    return json.loads(STORE.read_text())


def _save(rows: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(rows, indent=2))


@app.post("/updates")
async def updates(request: Request) -> dict:
    payload = await request.json()
    rows = _load()
    rows.append(payload)
    _save(rows)
    return {"ok": True, "received": len(rows)}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    rows = _load()
    items = []
    for row in reversed(rows):
        pretty = json.dumps(row, indent=2)
        label = row.get("id") or row.get("workerId") or "update"
        event = row.get("event") or ""
        kind = "Bullhorn" if row.get("entity") else "VMS" if row.get("vendor") else "Update"
        items.append(
            f"<article><p class='meta'>{kind} · {label} · {event}</p><pre>{_escape(pretty)}</pre></article>"
        )
    body = "\n".join(items) or "<p class='empty'>No updates yet.</p>"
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
  </header>
  <main>{body}</main>
</body>
</html>"""


def _escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
