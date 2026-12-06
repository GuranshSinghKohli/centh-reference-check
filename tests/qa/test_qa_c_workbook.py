"""C. Workbook data quirks from data/candidate-export.xlsx, through the API the dashboard uses."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.db import get_session
from app.main import app
from app.models import Check, Message
from app.workflow import import_workbook


@pytest.fixture
def api():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
    return TestClient(app)


def _candidate(api, candidate_id):
    return next(row for row in api.get("/api/candidates").json() if row["candidate_id"] == candidate_id)


STAGES = [
    ("CAN-1012", "Withdrawn"),
    ("CAN-1026", "Withdrawn"),
    ("CAN-1018", "Applied"),
    ("CAN-1030", "Applied"),
    ("CAN-1011", "Interviewing"),
    ("CAN-1016", "Interviewing"),
    ("CAN-1022", "Interviewing"),
]


@pytest.mark.parametrize("candidate_id,stage", STAGES, ids=[f"{cid} {stage}" for cid, stage in STAGES])
def test_non_selected_stage_is_refused_with_a_reason(qa, api, candidate_id, stage):
    response = api.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": candidate_id})
    detail = response.json().get("detail", "")
    row = _candidate(api, candidate_id)
    qa(
        input=f"start a check for {candidate_id} ({stage})",
        expected=f"409 naming {stage}; candidate row marked ineligible_stage; no check",
        actual=f"{response.status_code} {detail}; issues {row['issues']}; checks {row['checks']}",
    )
    assert response.status_code == 409
    assert stage in detail and "not an eligible stage" in detail
    assert "ineligible_stage" in row["issues"] and row["checks"] == []


def test_duplicate_name_alex_morgan_is_resolved_by_id(qa, api):
    response = api.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": "CAN-1008"})
    check_id = response.json().get("check_id")
    detail = api.get(f"/api/checks/{check_id}").json() if check_id else {}
    rows = {cid: _candidate(api, cid) for cid in ("CAN-1007", "CAN-1008")}
    actual = (
        f"{response.status_code}; check for {detail.get('candidate', {}).get('candidate_id')} "
        f"({detail.get('candidate', {}).get('role')}); CAN-1007 checks {rows['CAN-1007']['checks']}; "
        f"issues {rows['CAN-1007']['issues']} / {rows['CAN-1008']['issues']}"
    )
    qa(input="start CAN-1008 (Alex Morgan, Physical Therapist)", expected="check for CAN-1008 only; both rows flagged duplicate_name", actual=actual)
    assert response.status_code == 201
    assert detail["candidate"]["candidate_id"] == "CAN-1008" and detail["candidate"]["role"] == "Physical Therapist"
    assert rows["CAN-1007"]["checks"] == []
    assert all("duplicate_name" in row["issues"] for row in rows.values())


def test_missing_time_zone_uses_a_default_and_shows_where_it_came_from(qa, api):
    check_id = api.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": "CAN-1006"}).json()["check_id"]
    candidate = api.get(f"/api/checks/{check_id}").json()["candidate"]
    with get_session() as session:
        check = session.get(Check, check_id)
        ask = session.exec(select(Message).where(Message.check_id == check_id, Message.direction == "outbound")).first().body
    qa(
        input="start CAN-1006 (no time zone in the export, 202 phone)",
        expected="zone America/New_York from the area code; source shown; flag time_zone_inferred; candidate asked to confirm",
        actual=f"zone {candidate['time_zone']} (source {candidate['time_zone_source']}); flags {check.flags}; ask: {ask[:160]}…",
    )
    assert candidate["time_zone"] == "America/New_York" and candidate["time_zone_source"] == "area_code"
    assert "time_zone_inferred" in check.flags
    assert "Reply with your time zone if that's wrong" in ask


def test_missing_email_still_works_by_sms(qa, api):
    response = api.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": "CAN-1009"})
    check_id = response.json()["check_id"]
    with get_session() as session:
        check = session.get(Check, check_id)
        sent = session.exec(select(Message).where(Message.check_id == check_id, Message.direction == "outbound")).all()
    qa(input="start CAN-1009 (no email)", expected="check started, collection text sent by SMS", actual=f"{check.state}; {[m.channel for m in sent]}")
    assert check.state == "awaiting_references" and [m.channel for m in sent] == ["sms"]


def test_missing_phone_is_handled_with_a_reason(qa, api):
    response = api.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": "CAN-1010"})
    check_id = response.json()["check_id"]
    row = _candidate(api, "CAN-1010")
    with get_session() as session:
        check = session.get(Check, check_id)
        sent = session.exec(select(Message).where(Message.check_id == check_id, Message.direction == "outbound")).all()
    channels = [m.channel for m in sent]
    qa(
        input="start CAN-1010 (no phone)",
        expected="the missing phone is shown as an import issue, and the check either goes to a person with a reason or uses the email channel the client allows",
        actual=f"{check.state} ({check.state_reason}); channels {channels}; issues {row['issues']}",
    )
    assert any("phone" in issue for issue in row["issues"])
    assert (check.state == "needs_review" and check.state_reason) or channels == ["email"]
