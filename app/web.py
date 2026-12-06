"""Server-rendered desk for the reference check engine."""

from __future__ import annotations

import hmac
import json
import logging
import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlmodel import select
from twilio.request_validator import RequestValidator

from app.channels.sms import messaging_mode, test_phone
from app.client_config import list_clients, load_client
from app.clock import as_utc, now
from app.display import display_transcript
from app.scoring import percent_of_achievable
from app.db import get_session
from app.metrics import average_seconds, current_stage_seconds, stage_spans
from app.models import CallAttempt, Candidate, Check, Event, Message, Reference, ReferenceAssessment
from app.samples import sample_reply
from app.scheduling import within_window, zone
from app.states import TERMINAL
from app.voice.vapi import payloads_dir
from app.workflow import (
    call_again,
    call_again_notice,
    cancel_check,
    rescore_check,
    contact_matches,
    effective_zone,
    handle_candidate_message,
    handle_inbound_sms,
    handle_reference_message,
    handle_vapi_event,
    import_workbook,
    record_simulated_outcome,
    reply_refused,
    start_call,
)

router = APIRouter()
log = logging.getLogger("uvicorn.error")
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
PIPELINE = [
    "awaiting_references",
    "contacting_references",
    "scheduled",
    "interviewing",
    "reporting",
    "completed",
]
SCENARIOS = [
    ("strong", "Strong corroboration"),
    ("mismatch", "Dates and title do not match"),
    ("concerning", "Patient-safety concern, would not rehire"),
    ("protected", "Reference volunteers medical information"),
    ("generic", "Hesitant and generic"),
    ("identity", "Strong answers, but name and organization do not match"),
    ("failed", "No answer"),
]


def _duration(seconds: int) -> str:
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def _clock(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60}:{total % 60:02d}"


UNSCORED = {"llm_unavailable", "missing_openai_key"}


def _call_summary(ref: Reference, attempts: list[CallAttempt], tz_name: str | None) -> dict | None:
    """What the desk shows about a reference's calls: the last outcome and when the next try is."""
    if not attempts:
        return None
    last = max(attempts, key=lambda row: row.id or 0)
    if last.status == "in_progress":
        outcome = "in progress"
    elif last.status == "failed":
        outcome = (last.ended_reason or "failed").split(":")[0].replace("_", " ")
    elif last.status == "interrupted":
        left = len(((last.structured_answers or {}).get("progress") or {}).get("remaining") or [])
        outcome = f"interrupted, {left} question{'s' if left != 1 else ''} left"
    elif last.ended_reason in UNSCORED:
        outcome = f"completed, not scored ({last.ended_reason.replace('_', ' ')})"
    else:
        outcome = "completed"
    retry = ref.scheduled_at if ref.status == "scheduled" and last.status in {"failed", "interrupted"} else None
    spoken = next((row for row in sorted(attempts, key=lambda row: row.id or 0, reverse=True) if (row.structured_answers or {}).get("identity")), None)
    heard = next((row for row in sorted(attempts, key=lambda row: row.id or 0, reverse=True) if row.transcript), None)
    return {
        "transcript": display_transcript(heard.transcript) if heard else [],
        "identity": spoken.structured_answers["identity"] if spoken else None,
        "outcome": outcome,
        "ended_reason": last.vapi_ended_reason or (last.ended_reason if last.status == "failed" else None),
        "started_at": _when(last.started_at, tz_name),
        "started_at_utc": as_utc(last.started_at).isoformat(),
        "override": last.window_override,
        "next_retry": _when(retry, tz_name) if retry else None,
        "next_retry_utc": as_utc(retry).isoformat() if retry else None,
        "attempts": len(attempts),
    }


def _when(moment, tz_name: str | None) -> str:
    utc = as_utc(moment)
    local = utc.astimezone(zone(tz_name))
    return f"{local.strftime('%a %b %d, %-I:%M:%S %p %Z')} ({utc.strftime('%H:%M:%S')} UTC)"


templates.env.filters["duration"] = _duration
templates.env.filters["clock"] = _clock
templates.env.globals["pipeline"] = PIPELINE
templates.env.globals["test_phone"] = test_phone
templates.env.globals["percent_of_achievable"] = percent_of_achievable


def _checks(session) -> list[dict]:
    moment = now()
    stuck_after = int(os.getenv("STUCK_AFTER_SECONDS", "172800"))
    rows = []
    events = session.exec(select(Event)).all()
    by_check: dict[str, list[Event]] = {}
    for event in events:
        by_check.setdefault(event.check_id, []).append(event)
    for check in session.exec(select(Check)).all():
        candidate = session.get(Candidate, check.candidate_id)
        spans = stage_spans(by_check.get(check.check_id, []), moment)
        age = current_stage_seconds(by_check.get(check.check_id, []), moment)
        stuck = check.state == "needs_review" or (
            check.state not in TERMINAL and age >= stuck_after
        )
        rows.append(
            {
                "check": check,
                "candidate": candidate,
                "age": age,
                "stuck": stuck,
                "spans": spans,
            }
        )
    rows.sort(key=lambda row: row["check"].updated_at, reverse=True)
    return rows


def _redirect(check_id: str, notice: str) -> RedirectResponse:
    return RedirectResponse(f"/checks/{check_id}?notice={notice}", status_code=303)


@router.get("/", response_class=HTMLResponse)
def home(request: Request, notice: str | None = None):
    with get_session() as session:
        rows = _checks(session)
        averages = average_seconds([row["spans"] for row in rows])
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["check"].state] = counts.get(row["check"].state, 0) + 1
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "rows": rows,
                "clients": list_clients(),
                "counts": counts,
                "averages": averages,
                "stuck": [row for row in rows if row["stuck"]],
                "notice": notice,
                "duration": _duration,
            },
        )


@router.get("/partials/checks", response_class=HTMLResponse)
def checks_partial(request: Request):
    with get_session() as session:
        return templates.TemplateResponse(
            request,
            "partials/table.html",
            {"rows": _checks(session), "duration": _duration},
        )


@router.get("/clients", response_class=HTMLResponse)
def clients_page(request: Request):
    return templates.TemplateResponse(request, "clients.html", {"clients": list_clients()})


@router.post("/clients/{client_id}/import")
def import_client(client_id: str):
    try:
        load_client(client_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    if messaging_mode() == "live":
        # Every message would land on TEST_PHONE, so live mode starts one check at a time.
        with get_session() as session:
            summary = import_workbook(session, client_id, only=set())
        notice = (
            f"Live mode: {summary['candidates']} candidates loaded, no checks started. "
            "Start one with: python scripts/live_check.py " + client_id + " CAN-1001"
        )
        return RedirectResponse(f"/?notice={notice}", status_code=303)
    with get_session() as session:
        summary = import_workbook(session, client_id)
    notice = (
        f"{summary['checks_started']} checks started for {client_id.replace('_', ' ')}, "
        f"{summary['skipped_stage']} skipped for stage, {summary['needs_review']} need a person"
    )
    return RedirectResponse(f"/?notice={notice}", status_code=303)


@router.get("/checks/{check_id}", response_class=HTMLResponse)
def check_detail(request: Request, check_id: str, notice: str | None = None):
    with get_session() as session:
        check = session.get(Check, check_id)
        if check is None:
            raise HTTPException(404, "No check with that id")
        candidate = session.get(Candidate, check.candidate_id)
        config = load_client(check.client_id)
        refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
        messages = session.exec(select(Message).where(Message.check_id == check_id)).all()
        events = session.exec(select(Event).where(Event.check_id == check_id)).all()
        attempts = []
        assessments = {}
        calls = {}
        rings = {}
        for ref in refs:
            ref_attempts = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id)).all()
            attempts.extend(ref_attempts)
            calls[ref.ref_id] = _call_summary(ref, list(ref_attempts), effective_zone(candidate, ref))
            rings[ref.ref_id] = contact_matches(session, ref, check.candidate_id)
            rows = session.exec(select(ReferenceAssessment).where(ReferenceAssessment.ref_id == ref.ref_id)).all()
            if rows:
                assessments[ref.ref_id] = sorted(rows, key=lambda row: row.id or 0)[-1]
        spans = stage_spans(list(events), now())
        window_open = within_window(now(), effective_zone(candidate), config.call_window)
        return templates.TemplateResponse(
            request,
            "check.html",
            {
                "check": check,
                "candidate": candidate,
                "config": config,
                "refs": refs,
                "messages": sorted(messages, key=lambda item: item.created_at),
                "events": sorted(events, key=lambda item: (item.created_at, item.id or 0)),
                "attempts": attempts,
                "assessments": assessments,
                "calls": calls,
                "rings": rings,
                "spans": spans,
                "notice": notice,
                "scenarios": SCENARIOS,
                "window_open": window_open,
                "zone_name": effective_zone(candidate),
                "sample": sample_reply(config, check.candidate_id),
                "terminal": check.state in TERMINAL,
                "live_mode": messaging_mode() == "live",
            },
        )


@router.post("/checks/{check_id}/reply")
def candidate_reply(check_id: str, body: str = Form(""), sample: str = Form("")):
    with get_session() as session:
        check = session.get(Check, check_id)
        if check is None:
            raise HTTPException(404, "No check with that id")
        config = load_client(check.client_id)
        text = sample_reply(config, check.candidate_id) if sample else body
        try:
            handle_candidate_message(session, check_id, text, test_phone())
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return _redirect(check_id, "Candidate reply recorded")


@router.post("/checks/{check_id}/cancel")
def cancel(check_id: str):
    with get_session() as session:
        try:
            cancel_check(session, check_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
    return _redirect(check_id, "Check cancelled")


@router.post("/checks/{check_id}/rescore")
def rescore(check_id: str):
    with get_session() as session:
        try:
            after = rescore_check(session, check_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            return _redirect(check_id, str(exc))
    return _redirect(check_id, f"Re-scored from the transcripts: {(after['result'] or '').upper()}")


@router.post("/references/{ref_id}/reply")
def reference_reply(ref_id: str, body: str = Form(...)):
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise HTTPException(404, "No reference with that id")
        check_id = ref.check_id
        refused = reply_refused(ref, session.get(Check, check_id))
        if refused:
            return _redirect(check_id, f"Reply not applied: {refused}")
        handle_reference_message(session, ref_id, body, test_phone())
    return _redirect(check_id, "Reference reply recorded")


@router.post("/references/{ref_id}/call")
def live_call(ref_id: str):
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise HTTPException(404, "No reference with that id")
        check_id = ref.check_id
        if messaging_mode() != "live":
            return _redirect(check_id, "Live calls need MESSAGING_MODE=live")
        # An operator override: skips the call window and the scheduled time.
        attempt = start_call(session, ref_id, force=True)
        if attempt is None:
            check = session.get(Check, check_id)
            notice = f"No call placed: the check is {check.state.replace('_', ' ') if check else 'missing'}"
        elif attempt.status == "failed":
            notice = f"Vapi call failed: {attempt.ended_reason}"
        else:
            notice = f"Calling TEST_PHONE now (Vapi call {attempt.vapi_call_id})"
    return _redirect(check_id, notice)


@router.post("/references/{ref_id}/call-again")
def call_reference_again(ref_id: str):
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise HTTPException(404, "No reference with that id")
        name, check_id = ref.name, ref.check_id
        try:
            notice = call_again_notice(name, call_again(session, ref_id))
        except ValueError as exc:
            notice = str(exc)
    return _redirect(check_id, notice)


@router.post("/references/{ref_id}/interview")
def interview(ref_id: str, scenario: str = Form("strong")):
    with get_session() as session:
        ref = session.get(Reference, ref_id)
        if ref is None:
            raise HTTPException(404, "No reference with that id")
        record_simulated_outcome(session, ref_id, scenario)
        check_id = ref.check_id
    return _redirect(check_id, "Interview recorded")


def _twilio_signature_ok(request: Request, params: dict[str, str]) -> bool:
    signature = request.headers.get("X-Twilio-Signature")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    if not signature or not token:
        return False
    # Twilio signs the public URL it posted to, which differs from request.url behind a tunnel or proxy.
    url = os.getenv("PUBLIC_BASE_URL", str(request.base_url)).rstrip("/") + request.url.path
    if request.url.query:
        url += f"?{request.url.query}"
    return RequestValidator(token).validate(url, params, signature)


def _vapi_secret_ok(request: Request) -> bool:
    expected = os.getenv("VAPI_WEBHOOK_SECRET")
    supplied = request.headers.get("X-Vapi-Secret")
    if not expected or not supplied:
        return False
    return hmac.compare_digest(expected.encode(), supplied.encode())


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.post("/webhooks/twilio/sms")
async def twilio_sms(request: Request, background: BackgroundTasks):
    form = await request.form()
    if messaging_mode() == "live":
        params = {key: str(value) for key, value in form.multi_items()}
        if not _twilio_signature_ok(request, params):
            raise HTTPException(403, "Invalid Twilio signature")
    body = str(form.get("Body") or "")
    sender = str(form.get("From") or "")
    # Twilio times out after 15 seconds and parsing may call OpenAI, so answer first and work after.
    background.add_task(_process_inbound_sms, sender, body)
    return Response(EMPTY_TWIML, media_type="text/xml")


EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response/>'


def _process_inbound_sms(sender: str, body: str) -> None:
    with get_session() as session:
        try:
            handle_inbound_sms(session, sender, body)
        except LookupError as exc:
            log.warning("Inbound SMS from %s ignored: %s", sender, exc)
        except Exception:
            log.exception("Inbound SMS from %s failed", sender)


@router.post("/webhooks/vapi")
async def vapi_webhook(request: Request, background: BackgroundTasks):
    if not _vapi_secret_ok(request):
        raise HTTPException(403, "Invalid Vapi webhook secret")
    payload = await request.json()
    if os.getenv("VAPI_CAPTURE_PAYLOADS") == "1":
        _capture_vapi_payload(payload)
    # Scoring an end-of-call report can take several OpenAI calls; Vapi only needs the 200.
    background.add_task(_process_vapi_event, payload)
    return {"ok": True}


def _capture_vapi_payload(payload: dict) -> None:
    """Raw payloads include the transcript, so they stay in data/, which git ignores."""
    folder = payloads_dir()
    folder.mkdir(parents=True, exist_ok=True)
    kind = str(((payload.get("message") or {}).get("type")) or "unknown").replace("/", "-")
    (folder / f"{now().strftime('%Y%m%dT%H%M%S%f')}-{kind}.json").write_text(json.dumps(payload, indent=2))


def _process_vapi_event(payload: dict) -> None:
    with get_session() as session:
        try:
            handle_vapi_event(session, payload)
        except Exception:
            log.exception("Vapi webhook processing failed")
