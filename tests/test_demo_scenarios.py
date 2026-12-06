"""scripts/demo.py seeds one named backup scenario per demo talking point, each in its expected state."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest

from tests.test_isolation import DEMO_MOCK_ATS, OFFLINE_DEMO, ROOT

EXPECTED = [
    "Clear",
    "Review – low source",
    "Review – reference ring",
    "Review – identity mismatch",
    "Review – concerning signal",
    "Redaction example",
    "Not enough references",
    "Metro Health check",
]


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("demo")
    log = tmp / "ats_urls.txt"
    env = {**os.environ, "DEMO_DATABASE": str(tmp / "demo.db"), "ATS_URL_LOG": str(log), "MOCK_ATS_URL": "http://127.0.0.1:8001"}
    result = subprocess.run([sys.executable, "-c", OFFLINE_DEMO], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stderr
    checks = dict(re.findall(r"^(.+?): (CHK-[0-9A-F]{8}) ", result.stdout, re.M))
    db = sqlite3.connect(tmp / "demo.db")
    db.row_factory = sqlite3.Row
    yield checks, db, log.read_text().split()
    db.close()


def _check(demo, name):
    checks, db, _ = demo
    row = db.execute("select * from checks where check_id = ?", (checks[name],)).fetchone()
    return dict(row) | {"flags": json.loads(row["flags"] or "[]")}


def test_every_named_scenario_is_seeded_and_printed(demo):
    checks, _, _ = demo
    assert list(checks) == EXPECTED


def test_clear(demo):
    check = _check(demo, "Clear")
    assert (check["state"], check["overall_recommendation"]) == ("completed", "clear")


def test_review_low_source(demo):
    check = _check(demo, "Review – low source")
    assert (check["overall_recommendation"], check["source_confidence"]) == ("review", "low")


def test_review_reference_ring(demo):
    check = _check(demo, "Review – reference ring")
    assert "reference_ring" in check["flags"] and check["overall_recommendation"] == "review"


def test_review_identity_mismatch(demo):
    check = _check(demo, "Review – identity mismatch")
    assert "identity_mismatch" in check["flags"] and check["overall_recommendation"] == "review"


def test_review_concerning_signal(demo):
    check = _check(demo, "Review – concerning signal")
    assert (check["candidate_signal"], check["overall_recommendation"]) == ("concerning", "review")


def test_redaction_example(demo):
    _, db, _ = demo
    check = _check(demo, "Redaction example")
    redactions = db.execute("select payload from events where check_id = ? and type = 'redaction'", (check["check_id"],)).fetchall()
    assert redactions and all("category" in json.loads(row[0]) for row in redactions)


def test_not_enough_references(demo):
    check = _check(demo, "Not enough references")
    assert (check["state"], check["state_reason"]) == ("needs_review", "not_enough_references")


def test_metro_health_check(demo):
    check = _check(demo, "Metro Health check")
    assert check["client_id"] == "metro_health_vms" and check["state"] == "completed"


def test_scenarios_post_only_to_the_demo_mock_ats(demo):
    _, _, urls = demo
    assert urls and set(urls) == {f"{DEMO_MOCK_ATS}/updates"}
