"""HTTP API. Run: uvicorn app.main:app --reload --port 8000  (docs at /docs)"""
import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import ats, workflow
from .client_config import load_clients
from .db import connect, init_db, row_to_dict
from .importer import import_workbook
from .states import InvalidTransition

app = FastAPI(title="Centh Reference Check Engine")
DEFAULT_WORKBOOK = os.path.join(os.path.dirname(__file__), "..", "data", "candidate-export.xlsx")


@app.on_event("startup")
def _startup():
    init_db()


class StartCheck(BaseModel):
    candidate_id: str
    client_id: str


class Inbound(BaseModel):
    body: str
    party: str = "candidate"          # 'candidate' or a ref_id
    channel: str = "simulated"


class StageChange(BaseModel):
    hiring_stage: str


class Cancel(BaseModel):
    reason: str = "Cancelled by hiring team"


@app.post("/import")
def import_candidates(path: str | None = None):
    return import_workbook(path or DEFAULT_WORKBOOK)


@app.get("/clients")
def clients():
    return {cid: c.model_dump() for cid, c in load_clients().items()}


@app.get("/candidates")
def candidates(stage: str | None = None):
    with connect() as conn:
        q, args = "SELECT * FROM candidates", ()
        if stage:
            q, args = q + " WHERE hiring_stage = ?", (stage,)
        return [row_to_dict(r) for r in conn.execute(q + " ORDER BY candidate_id", args).fetchall()]


@app.post("/checks")
def start(req: StartCheck):
    try:
        return workflow.start_check(req.candidate_id, req.client_id)
    except workflow.EligibilityError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/checks")
def list_checks():
    with connect() as conn:
        return [row_to_dict(r) for r in conn.execute(
            "SELECT check_id, candidate_id, client_id, state, state_reason, flags, updated_at FROM checks "
            "ORDER BY created_at DESC").fetchall()]


@app.get("/checks/{check_id}")
def get_check(check_id: str):
    try:
        return workflow.get_check(check_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Check not found")


@app.post("/checks/{check_id}/inbound")
def inbound(check_id: str, msg: Inbound):
    """Simulate (or relay) a reply. Twilio/Resend webhooks will call this once wired up."""
    try:
        if msg.party == "candidate":
            return workflow.handle_candidate_reply(check_id, msg.body, msg.channel)
        raise HTTPException(status_code=501, detail="Reference replies are handled in the next build step")
    except KeyError:
        raise HTTPException(status_code=404, detail="Check not found")


@app.post("/checks/{check_id}/cancel")
def cancel(check_id: str, req: Cancel):
    try:
        return workflow.cancel_check(check_id, req.reason)
    except (KeyError, InvalidTransition) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/ats/candidates/{candidate_id}/stage")
def ats_stage_change(candidate_id: str, req: StageChange):
    """Inbound from the ATS: e.g. candidate withdrew while the check was running."""
    return {"cancelled_checks": workflow.update_candidate_stage(candidate_id, req.hiring_stage)}


@app.post("/ats/retry")
def ats_retry():
    return ats.deliver_pending()
