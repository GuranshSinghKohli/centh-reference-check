from datetime import datetime

import pytest

from app import workflow
from app.db import connect, row_to_dict
from app.parsing import parse_references

YEAR = datetime.now().year

GOOD_REPLY = f"""Here you go:
1. Sarah Lee, Charge Nurse at Mercy Hospital, my direct supervisor {YEAR-3}-present, 416-555-0199, sarah.lee@mercy.org
2. Tom Brown - coworker at City Clinic, {YEAR-2} to {YEAR-1}, 647-555-0142, tom.brown@cityclinic.com
"""


def cand(cid):
    with connect() as conn:
        return row_to_dict(conn.execute("SELECT * FROM candidates WHERE candidate_id=?", (cid,)).fetchone())


# ---------- import ----------

def test_import_flags_edge_cases():
    assert "missing_time_zone" in cand("CAN-1006")["import_issues"]
    assert "duplicate_name" in cand("CAN-1007")["import_issues"]
    assert "duplicate_name" in cand("CAN-1008")["import_issues"]
    assert "missing_email" in cand("CAN-1009")["import_issues"]
    assert "missing_phone" in cand("CAN-1010")["import_issues"]
    assert "stage_withdrawn" in cand("CAN-1012")["import_issues"]
    assert cand("CAN-1001")["import_issues"] == []


# ---------- eligibility ----------

@pytest.mark.parametrize("cid", ["CAN-1011", "CAN-1012", "CAN-1018"])  # interviewing, withdrawn, applied
def test_ineligible_stages_rejected(cid):
    with pytest.raises(workflow.EligibilityError):
        workflow.start_check(cid, "sunrise_staffing")


def test_no_duplicate_active_check():
    workflow.start_check("CAN-1001", "sunrise_staffing")
    with pytest.raises(workflow.EligibilityError):
        workflow.start_check("CAN-1001", "sunrise_staffing")


def test_missing_email_falls_back_to_sms():
    check = workflow.start_check("CAN-1009", "sunrise_staffing")
    assert check["messages"][0]["channel"] == "sms"
    assert "candidate_missing_email" in check["flags"]


def test_missing_time_zone_asks_candidate_and_learns_it():
    check = workflow.start_check("CAN-1006", "sunrise_staffing")
    assert "time zone" in check["messages"][0]["body"].lower()
    check = workflow.handle_candidate_reply(check["check_id"], "I'm on Central time.\n" + GOOD_REPLY)
    assert check["candidate"]["time_zone"] == "America/Chicago"


# ---------- parsing ----------

def test_rule_parser():
    refs = parse_references(GOOD_REPLY)
    assert len(refs) == 2
    sarah, tom = refs
    assert sarah["name"] == "Sarah Lee" and sarah["is_supervisor"] and sarah["phone"] == "+14165550199"
    assert sarah["organization"] == "Mercy Hospital" and sarah["worked_to"] == YEAR
    assert tom["name"] == "Tom Brown" and not tom["is_supervisor"] and tom["email"] == "tom.brown@cityclinic.com"


# ---------- collection flow ----------

def test_happy_path_moves_to_contacting_references():
    check = workflow.start_check("CAN-1001", "sunrise_staffing")
    check = workflow.handle_candidate_reply(check["check_id"], GOOD_REPLY)
    assert check["state"] == "contacting_references"
    assert [r["status"] for r in check["references"]] == ["contacted", "contacted"]
    outreach = [m for m in check["messages"] if m["party"].startswith("REF")]
    assert len(outreach) == 2 and "automated assistant" in outreach[0]["body"]


def test_incomplete_reply_gets_targeted_follow_up_then_merges():
    check = workflow.start_check("CAN-1003", "sunrise_staffing")
    first = f"1. Sarah Lee, Charge Nurse at Mercy Hospital, supervisor {YEAR-2}-present, 416-555-0199\n"
    check = workflow.handle_candidate_reply(check["check_id"], first)
    assert check["state"] == "awaiting_references"
    assert "send 1 more" in check["messages"][-1]["body"]
    second = f"Tom Brown - coworker at City Clinic, {YEAR-2} to {YEAR-1}, 647-555-0142"
    check = workflow.handle_candidate_reply(check["check_id"], second)
    assert check["state"] == "contacting_references"


def test_reference_using_candidates_own_phone_is_rejected_and_flagged():
    check = workflow.start_check("CAN-1001", "sunrise_staffing")  # candidate phone 202-555-0100
    reply = (f"1. Sarah Lee, Charge Nurse at Mercy Hospital, supervisor {YEAR-2}-present, 202-555-0100\n"
             f"2. Tom Brown - coworker at City Clinic, {YEAR-2} to {YEAR-1}, 647-555-0142\n")
    check = workflow.handle_candidate_reply(check["check_id"], reply)
    assert check["state"] == "awaiting_references"
    assert any(f.startswith("reference_phone_matches_candidate") for f in check["flags"])
    assert "same as yours" in check["messages"][-1]["body"]


def test_gives_up_to_human_review_after_max_attempts():
    check = workflow.start_check("CAN-1001", "sunrise_staffing")
    for _ in range(3):
        check = workflow.handle_candidate_reply(check["check_id"], "Can I send these later?")
    assert check["state"] == "needs_review"


# ---------- second client: different rules ----------

def test_metro_health_requires_supervisor_three_refs_and_recency():
    check = workflow.start_check("CAN-1001", "metro_health_vms")
    assert "directly supervised" in check["messages"][0]["body"]
    assert "3 professional references" in check["messages"][0]["body"]
    reply = (f"1. Tom Brown - coworker at City Clinic, {YEAR-1} to {YEAR}, 647-555-0142, tom@cityclinic.com\n"
             f"2. Ana Ruiz - colleague at City Clinic, {YEAR-1} to {YEAR}, 647-555-0143, ana@cityclinic.com\n"
             f"3. Old Boss - manager at Old Place, 2015 to 2017, 647-555-0144, boss@oldplace.com\n")
    check = workflow.handle_candidate_reply(check["check_id"], reply)
    body = check["messages"][-1]["body"]
    assert check["state"] == "awaiting_references"
    assert "last 2 years" in body and "directly supervised" in body


def test_withdrawn_mid_check_cancels():
    check = workflow.start_check("CAN-1001", "sunrise_staffing")
    cancelled = workflow.update_candidate_stage("CAN-1001", "Withdrawn")
    assert cancelled == [check["check_id"]]
    assert workflow.get_check(check["check_id"])["state"] == "cancelled"


def test_ats_events_follow_client_config():
    a = workflow.start_check("CAN-1001", "sunrise_staffing")
    b = workflow.start_check("CAN-1003", "metro_health_vms")
    with connect() as conn:
        events = {r["check_id"]: [] for r in conn.execute("SELECT check_id FROM ats_outbox")}
        for r in conn.execute("SELECT check_id, event FROM ats_outbox"):
            events[r["check_id"]].append(r["event"])
    assert events.get(a["check_id"]) == ["check_started"]       # Sunrise wants started events
    assert b["check_id"] not in events                           # Metro only wants final results
