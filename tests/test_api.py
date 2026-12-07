"""JSON API for the Next.js dashboard: one shape test and one edge case per endpoint."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.main import app, frontend_origins
from app.models import Check, Reference
from app.samples import sample_reply
from app.scoring import score_breakdown, score_source
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook, record_simulated_outcome

client = TestClient(app)


def _check(session, client_id, candidate_id):
    return session.exec(select(Check).where(Check.client_id == client_id, Check.candidate_id == candidate_id)).one()


def _finish(candidate_id, scenario, client_id="sunrise_staffing"):
    """Import one candidate and run the check to completion with a simulated interview."""
    with get_session() as session:
        import_workbook(session, client_id, only={candidate_id})
        check_id = _check(session, client_id, candidate_id).check_id
        handle_candidate_message(session, check_id, sample_reply(load_client(client_id), candidate_id))
        for ref in session.exec(select(Reference).where(Reference.check_id == check_id)).all():
            if ref.status == "contacted":
                handle_reference_message(session, ref.ref_id, "I'm free now")
        for ref in session.exec(select(Reference).where(Reference.check_id == check_id)).all():
            if ref.status == "scheduled":
                record_simulated_outcome(session, ref.ref_id, scenario)
        return check_id


def _open(candidate_id, client_id="sunrise_staffing"):
    with get_session() as session:
        import_workbook(session, client_id, only={candidate_id})
        return _check(session, client_id, candidate_id).check_id


# ---- meta ----


def test_meta_reports_mode_and_links():
    body = client.get("/api/meta").json()
    assert body["mode"] == "simulated"
    assert body["test_phone"] == "+15555550199"
    assert body["mock_ats_url"] == "http://127.0.0.1:8001"
    assert body["pipeline"][0] == "awaiting_references" and body["pipeline"][-1] == "completed"
    assert {"value": "strong", "label": "Strong corroboration"} in body["scenarios"]


def test_meta_reports_live_mode(monkeypatch):
    monkeypatch.setenv("MESSAGING_MODE", "live")
    assert client.get("/api/meta").json()["mode"] == "live"


# ---- overview ----


def test_overview_kpis():
    _finish("CAN-1001", "strong")
    _finish("CAN-1003", "mismatch")
    _open("CAN-1002")
    body = client.get("/api/overview").json()
    assert body["total_checks"] == 3 and body["active_checks"] == 1
    assert body["checks_by_state"] == {"completed": 2, "awaiting_references": 1}
    assert (body["clear_count"], body["review_count"], body["review_percent"]) == (1, 1, 50)
    assert body["completed_today"] == 2
    assert isinstance(body["avg_time_to_clear_seconds"], int)
    assert sum(body["confidence_distribution"].values()) == 2
    assert set(body["signal_distribution"]) == {"positive", "mixed", "concerning"}
    assert {row["state"] for row in body["time_in_stage"]} >= {"awaiting_references", "completed"}
    assert body["needs_attention"] == []


def test_overview_on_an_empty_database():
    body = client.get("/api/overview").json()
    assert body["total_checks"] == 0
    assert body["review_percent"] is None and body["avg_time_to_clear_seconds"] is None
    assert body["checks_by_state"] == {} and body["needs_attention"] == []


def test_overview_lists_checks_that_need_a_person():
    check_id = _open("CAN-1009")
    with get_session() as session:
        check = session.get(Check, check_id)
        check.state = "needs_review"
        session.add(check)
        session.commit()
    attention = client.get("/api/overview").json()["needs_attention"]
    assert [row["check_id"] for row in attention] == [check_id]
    assert attention[0]["candidate_name"] == "Taylor Kim"


# ---- checks list ----


def test_checks_list_shape_and_filters():
    done = _finish("CAN-1001", "strong")
    waiting = _open("CAN-1002")
    rows = client.get("/api/checks").json()
    assert {row["check_id"] for row in rows} == {done, waiting}
    row = next(row for row in rows if row["check_id"] == done)
    assert row["candidate_name"] == "Elena Park" and row["client_name"] == "Sunrise Staffing"
    assert (row["state"], row["overall_recommendation"]) == ("completed", "clear")
    assert row["source_confidence"] and row["candidate_signal"] and row["updated_at"].endswith("Z")
    assert [r["check_id"] for r in client.get("/api/checks", params={"state": "awaiting_references"}).json()] == [waiting]
    assert [r["check_id"] for r in client.get("/api/checks", params={"q": "elena"}).json()] == [done]
    assert len(client.get("/api/checks", params={"client": "sunrise_staffing"}).json()) == 2


def test_checks_list_with_no_match_is_empty():
    _open("CAN-1002")
    assert client.get("/api/checks", params={"client": "metro_health_vms"}).json() == []
    assert client.get("/api/checks", params={"q": "nobody"}).json() == []


# ---- check detail ----


def test_check_detail_shape():
    check_id = _finish("CAN-1001", "strong")
    body = client.get(f"/api/checks/{check_id}").json()
    assert set(body) == {
        "check", "candidate", "client", "window_open", "zone_name", "sample_reply", "stages", "spans", "events",
        "references", "findings", "positive_evidence", "redactions", "unconfirmed_names", "messages", "ats_updates",
    }
    assert body["check"]["overall_recommendation"] == "clear" and body["check"]["terminal"] is True
    assert body["check"]["narrative"].startswith("Elena Park")
    assert body["candidate"]["full_name"] == "Elena Park"
    assert body["client"]["references_required"] == 2 and body["client"]["call_window"] == "9:00–17:00, weekdays"
    assert [stage["status"] for stage in body["stages"]] == ["done"] * 6
    ref = body["references"][0]
    assert ref["last_call"]["outcome"] == "completed"
    assert ref["identity"]["reference_name"]["status"] in {"confirmed", "unconfirmed"}
    assessment = ref["assessment"]
    assert assessment["source_percent"] == round(assessment["source_score"] * 100 / assessment["source_achievable"])
    assert sum(rule["earned"] for rule in assessment["breakdown"]) == assessment["source_score"]
    assert {rule["id"] for rule in assessment["breakdown"]} >= {"relationship", "dates", "title", "supervisor", "email_domain", "examples"}
    finding = body["findings"][0]
    assert finding["quote"] and isinstance(finding["t_seconds"], float) and finding["ref_name"]
    assert {m["party_label"] for m in body["messages"]} >= {"Candidate"}
    assert all(m["address_sent_to"] == "+15555550199" for m in body["messages"] if m["direction"] == "outbound")
    assert body["ats_updates"][0]["event"] == "completed" and body["ats_updates"][0]["payload"]["entity"] == "Candidate"


def test_check_detail_shows_positive_evidence_quoted_from_the_transcript():
    check_id = _finish("CAN-1001", "strong")
    body = client.get(f"/api/checks/{check_id}").json()
    evidence = body["positive_evidence"]
    assert {item["kind"] for item in evidence} == {"example", "rehire"}
    lines = {ref["ref_id"]: [line["text"] for line in ref["transcript"]] for ref in body["references"]}
    for item in evidence:
        assert item["ref_name"] and isinstance(item["t_seconds"], float)
        assert any(item["quote"] in text or text in item["quote"] for text in lines[item["ref_id"]])


def test_check_detail_unknown_id_is_a_clear_404():
    response = client.get("/api/checks/CHK-NOPE")
    assert response.status_code == 404
    assert response.json() == {"detail": "No check with that id"}


def test_check_detail_redactions_carry_category_and_time_only():
    check_id = _finish("CAN-1001", "protected")
    response = client.get(f"/api/checks/{check_id}")
    body = response.json()
    assert body["redactions"]
    assert all(set(item) == {"ref_id", "category", "t_seconds"} for item in body["redactions"])
    assert "medical leave" not in response.text and "surgery" not in response.text


def test_check_detail_marks_mismatch_findings_to_verify():
    check_id = _finish("CAN-1003", "mismatch")
    findings = client.get(f"/api/checks/{check_id}").json()["findings"]
    assert any("disagrees" in reason for finding in findings for reason in finding["verify"])


def test_check_detail_lists_unconfirmed_names():
    check_id = _finish("CAN-1001", "generic")
    body = client.get(f"/api/checks/{check_id}").json()
    unconfirmed = [item for item in body["unconfirmed_names"] if item["field"] == "reference_name"]
    assert unconfirmed and unconfirmed[0]["value"]


# ---- clients ----


def test_clients_show_each_clients_rules():
    rows = {row["client_id"]: row for row in client.get("/api/clients").json()}
    assert set(rows) == {"sunrise_staffing", "metro_health_vms"}
    sunrise, metro = rows["sunrise_staffing"], rows["metro_health_vms"]
    assert (sunrise["references_required"], metro["references_required"]) == (2, 3)
    assert (sunrise["require_supervisor"], metro["require_supervisor"]) == (False, True)
    assert (sunrise["ats"]["type"], metro["ats"]["type"]) == ("bullhorn", "vms")
    assert metro["max_years_since_worked_together"] == 2
    assert [q["id"] for q in metro["questions"]][:2] == ["reliability", "patient_safety"]


def test_clients_count_their_checks():
    _open("CAN-1002")
    rows = {row["client_id"]: row for row in client.get("/api/clients").json()}
    assert (rows["sunrise_staffing"]["active_checks"], rows["metro_health_vms"]["total_checks"]) == (1, 0)


# ---- candidates ----


def test_candidates_list_import_issues():
    client.post("/api/clients/sunrise_staffing/import")
    rows = {row["candidate_id"]: row for row in client.get("/api/candidates").json()}
    assert len(rows) == 30
    assert "missing_time_zone" in rows["CAN-1006"]["issues"]
    assert "missing_email" in rows["CAN-1009"]["issues"]
    assert "missing_phone" in rows["CAN-1010"]["issues"]
    assert "duplicate_name" in rows["CAN-1007"]["issues"] and "duplicate_name" in rows["CAN-1008"]["issues"]
    assert "ineligible_stage" in rows["CAN-1011"]["issues"] and rows["CAN-1011"]["eligible_for"] == []
    assert "ineligible_stage" in rows["CAN-1012"]["issues"]
    assert rows["CAN-1001"]["eligible_for"] == ["metro_health_vms", "sunrise_staffing"]
    assert rows["CAN-1001"]["checks"][0]["client_id"] == "sunrise_staffing"


def test_candidates_empty_before_import():
    assert client.get("/api/candidates").json() == []


# ---- actions: start, import, cancel ----


def test_start_check():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
    response = client.post("/api/checks", json={"client_id": "metro_health_vms", "candidate_id": "CAN-1002"})
    assert response.status_code == 201
    check_id = response.json()["check_id"]
    assert client.get(f"/api/checks/{check_id}").json()["check"]["state"] == "awaiting_references"


@pytest.mark.parametrize(
    "candidate_id, status, message",
    [
        ("CAN-1012", 409, "No check started: CAN-1012 is Withdrawn, not an eligible stage"),
        ("CAN-1011", 409, "No check started: CAN-1011 is Interviewing, not an eligible stage"),
        ("CAN-9999", 404, "No candidate CAN-9999; import the workbook first"),
    ],
)
def test_start_check_refusals(candidate_id, status, message):
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
    response = client.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": candidate_id})
    assert (response.status_code, response.json()["detail"]) == (status, message)


def test_start_check_refuses_a_duplicate():
    check_id = _open("CAN-1002")
    response = client.post("/api/checks", json={"client_id": "sunrise_staffing", "candidate_id": "CAN-1002"})
    assert response.status_code == 409 and check_id in response.json()["detail"]


def test_import_unknown_client_is_404():
    response = client.post("/api/clients/nobody/import")
    assert response.status_code == 404


def test_cancel_check():
    check_id = _open("CAN-1002")
    response = client.post(f"/api/checks/{check_id}/cancel")
    assert response.json() == {"ok": True, "message": "Check cancelled", "check_id": check_id, "vapi_call_id": None}
    again = client.post(f"/api/checks/{check_id}/cancel")
    assert (again.status_code, again.json()["detail"]) == (409, "Not cancelled: the check is already cancelled")


# ---- actions: live call ----


def test_live_call_refused_in_simulated_mode():
    check_id = _open("CAN-1002")
    with get_session() as session:
        handle_candidate_message(session, check_id, sample_reply(load_client("sunrise_staffing"), "CAN-1002"))
        ref_id = session.exec(select(Reference).where(Reference.check_id == check_id)).first().ref_id
    response = client.post(f"/api/references/{ref_id}/call")
    assert (response.status_code, response.json()["detail"]) == (409, "No call placed: live calls need MESSAGING_MODE=live")


def test_live_call_refused_when_the_check_is_completed(monkeypatch):
    check_id = _finish("CAN-1001", "strong")
    with get_session() as session:
        ref_id = session.exec(select(Reference).where(Reference.check_id == check_id)).first().ref_id
    monkeypatch.setenv("MESSAGING_MODE", "live")
    response = client.post(f"/api/references/{ref_id}/call")
    assert (response.status_code, response.json()["detail"]) == (409, "No call placed: the check is completed")


def test_live_call_placed(monkeypatch):
    check_id = _open("CAN-1002")
    with get_session() as session:
        handle_candidate_message(session, check_id, sample_reply(load_client("sunrise_staffing"), "CAN-1002"))
        ref_id = session.exec(select(Reference).where(Reference.check_id == check_id)).first().ref_id
    monkeypatch.setattr("app.workflow.place_call", lambda **kwargs: "vapi-123")
    monkeypatch.setenv("MESSAGING_MODE", "live")
    response = client.post(f"/api/references/{ref_id}/call")
    assert response.status_code == 200
    assert response.json()["vapi_call_id"] == "vapi-123"


# ---- actions: simulated replies ----


def test_simulated_replies_run_a_check_to_completion():
    check_id = _open("CAN-1002")
    assert client.post(f"/api/checks/{check_id}/reply", json={"sample": True}).json()["message"] == "Candidate reply recorded"
    refs = client.get(f"/api/checks/{check_id}").json()["references"]
    assert len(refs) == 2 and all(ref["can_reply"] for ref in refs)
    for ref in refs:
        client.post(f"/api/references/{ref['ref_id']}/reply", json={"body": "I'm free now"})
    for ref in client.get(f"/api/checks/{check_id}").json()["references"]:
        assert ref["can_interview"]
        assert client.post(f"/api/references/{ref['ref_id']}/interview", json={"scenario": "strong"}).status_code == 200
    assert client.get(f"/api/checks/{check_id}").json()["check"]["state"] == "completed"


def test_simulated_replies_are_refused_in_live_mode(monkeypatch):
    check_id = _open("CAN-1002")
    monkeypatch.setenv("MESSAGING_MODE", "live")
    response = client.post(f"/api/checks/{check_id}/reply", json={"sample": True})
    assert (response.status_code, response.json()["detail"]) == (409, "Simulated replies are only available when MESSAGING_MODE=simulated")


def test_interview_with_unknown_scenario_is_422():
    check_id = _open("CAN-1002")
    client.post(f"/api/checks/{check_id}/reply", json={"sample": True})
    ref_id = client.get(f"/api/checks/{check_id}").json()["references"][0]["ref_id"]
    response = client.post(f"/api/references/{ref_id}/interview", json={"scenario": "bogus"})
    assert (response.status_code, response.json()["detail"]) == (422, "Unknown scenario bogus")


# ---- CORS ----


def test_cors_allows_the_frontend_origin_only():
    allowed = client.options("/api/checks", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    refused = client.get("/api/checks", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in refused.headers


def test_frontend_origin_is_configurable(monkeypatch):
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3100/, http://desk.local")
    assert frontend_origins() == ["http://localhost:3100", "http://desk.local"]


# ---- score breakdown ----


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"claimed_title": None},
        {"recalled_from": None, "recalled_to": None},
        {"recalled_title": "nurse technician"},
        {"reference_ring": True, "concrete_examples": 0},
    ],
)
def test_breakdown_adds_up_to_the_score(overrides):
    values = dict(
        relationship_confirmed=True, claimed_from="2024-02", claimed_to="2025-11", recalled_from="2024-03", recalled_to="2025-10",
        claimed_title="Registered Nurse", recalled_title="registered nurse", supervisor_confirmed=True, email_domain_matches_org=True,
        concrete_examples=2, equals_candidate_contact=False, reference_ring=False,
    )
    result = score_source(**{**values, **overrides})
    rows = score_breakdown(result.reasons)
    assert sum(row["earned"] for row in rows) == result.score
    assert sum(row["possible"] for row in rows) == result.achievable
