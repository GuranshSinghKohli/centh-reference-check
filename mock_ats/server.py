"""Mock ATS / VMS. Run: uvicorn mock_ats.server:app --port 8001   then open http://localhost:8001

Stores every update it receives and shows them on a simple page, so the demo can show exactly
what the external system got and when.
"""
import html
import json
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

app = FastAPI(title="Mock ATS/VMS")
RECEIVED: list[dict] = []


@app.post("/ats/events")
async def receive(request: Request):
    data = await request.json()
    data["received_at"] = datetime.now().strftime("%H:%M:%S")
    RECEIVED.append(data)
    return {"ok": True, "count": len(RECEIVED)}


@app.get("/ats/events")
def events():
    return RECEIVED


@app.get("/", response_class=HTMLResponse)
def page():
    rows = "".join(
        f"<tr><td>{e['received_at']}</td><td>{html.escape(e['ats_type'])}</td><td>{html.escape(e['event'])}</td>"
        f"<td><pre>{html.escape(json.dumps(e['body'], indent=2))}</pre></td></tr>"
        for e in reversed(RECEIVED))
    return f"""<html><head><meta http-equiv="refresh" content="3"><title>Mock ATS</title>
    <style>body{{font-family:system-ui;margin:2rem}} td,th{{border-bottom:1px solid #ddd;padding:.5rem;
    vertical-align:top;text-align:left}} pre{{margin:0;font-size:12px}}</style></head>
    <body><h2>Mock ATS / VMS: received updates ({len(RECEIVED)})</h2>
    <table><tr><th>Time</th><th>System</th><th>Event</th><th>Payload</th></tr>{rows}</table></body></html>"""
