"""Runs the step-1 demo without starting any servers:  python -m scripts.demo_step1"""
import os
from datetime import datetime

os.environ.setdefault("MESSAGING_MODE", "simulated")
os.environ.setdefault("TEST_PHONE", "+15550000000")
os.environ.setdefault("TEST_EMAIL", "me@example.com")

from app import workflow  # noqa: E402
from app.db import init_db  # noqa: E402
from app.importer import import_workbook  # noqa: E402

Y = datetime.now().year


def banner(text):
    print("\n" + "=" * 80 + f"\n{text}\n" + "=" * 80)


init_db(reset=True)
banner("1. Import candidates and flag data problems")
summary = import_workbook(os.path.join(os.path.dirname(__file__), "..", "data", "candidate-export.xlsx"))
print(f"Imported {summary['imported']}, {summary['with_issues']} with issues:")
for cid, issues in summary["issues"].items():
    print(f"  {cid}: {', '.join(issues)}")

banner("2. Refuse a withdrawn candidate")
try:
    workflow.start_check("CAN-1012", "sunrise_staffing")
except workflow.EligibilityError as e:
    print("Blocked:", e)

banner("3. Sunrise: start a check for Elena Park (CAN-1001)")
check = workflow.start_check("CAN-1001", "sunrise_staffing")
cid = check["check_id"]

banner("4. Elena replies with only one reference -> targeted follow-up")
check = workflow.handle_candidate_reply(cid, f"Sarah Lee, Charge Nurse at Mercy Hospital, my supervisor {Y-2}-present, 416-555-0199")
print("State:", check["state"])

banner("5. Elena sends the second one -> references contacted with call times")
check = workflow.handle_candidate_reply(cid, f"Tom Brown - coworker at City Clinic, {Y-2} to {Y-1}, 647-555-0142")
print("State:", check["state"])
for r in check["references"]:
    print(f"  {r['name']:<10} supervisor={bool(r['is_supervisor'])}  {r['phone']}  status={r['status']}")

banner("6. Metro Health (second client, config only): 3 refs, a supervisor, last 2 years")
check2 = workflow.start_check("CAN-1003", "metro_health_vms")
check2 = workflow.handle_candidate_reply(check2["check_id"], (
    f"1. Tom Brown - coworker at City Clinic, {Y-1} to {Y}, 647-555-0142, tom@cityclinic.com\n"
    f"2. Ana Ruiz - colleague at City Clinic, {Y-1} to {Y}, 647-555-0143, ana@cityclinic.com\n"
    f"3. Jo King - manager at Old Place, 2015 to 2017, 647-555-0144, jo@oldplace.com"))
print("State:", check2["state"])
