"""scripts/autopilot.py runs scenarios in simulated mode, prints expected vs actual, and saves the check IDs."""

import json
import os
import re
import subprocess
import sys

import pytest

from tests.test_isolation import DEMO_MOCK_ATS, ROOT

OFFLINE_AUTOPILOT = """
import httpx, os, runpy, sys
class _Ok:
    def raise_for_status(self):
        return None
def _post(url, *args, **kwargs):
    with open(os.environ["ATS_URL_LOG"], "a") as log:
        log.write(url + "\\n")
    return _Ok()
httpx.post = _post
sys.argv = ["scripts/autopilot.py", *sys.argv[1:]]
runpy.run_path("scripts/autopilot.py", run_name="__main__")
"""


def _run(tmp_path, *args):
    env = {
        **os.environ,
        "AUTOPILOT_DATABASE": str(tmp_path / "autopilot.db"),
        "AUTOPILOT_RUNS": str(tmp_path / "runs.json"),
        "ATS_URL_LOG": str(tmp_path / "ats_urls.txt"),
        "MOCK_ATS_URL": "http://127.0.0.1:8001",
    }
    return subprocess.run([sys.executable, "-c", OFFLINE_AUTOPILOT, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)


@pytest.fixture(scope="module")
def whole_matrix(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("autopilot")
    return tmp, _run(tmp, "--all")


def test_all_runs_every_scenario_and_passes(whole_matrix):
    tmp, result = whole_matrix
    assert result.returncode == 0, result.stdout + result.stderr
    assert "7/7 scenarios passed (simulated)" in result.stdout
    assert result.stdout.count("=> PASS") == 7


def test_each_table_shows_expected_and_actual_side_by_side(whole_matrix):
    _, result = whole_matrix
    block = result.stdout[result.stdout.index("one_negative (CHK-") :].split("\n\n")[0]
    assert re.search(r"check\s+expected\s+actual", block)
    for label, value in [("source level", "high"), ("signal", "concerning"), ("result", "REVIEW"), ("flags", "-"), ("redactions", "-")]:
        assert re.search(rf"{label}\s+{value}\s+{value}\s+PASS", block), label
    protected = result.stdout[result.stdout.index("protected_info (CHK-") :].split("\n\n")[0]
    assert re.search(r"redactions\s+1 item redacted: medical\s+1 item redacted: medical\s+PASS", protected)


def test_check_ids_are_saved_for_the_dashboard(whole_matrix):
    tmp, result = whole_matrix
    saved = json.loads((tmp / "runs.json").read_text())
    assert saved["mode"] == "simulated" and saved["database"].endswith("autopilot.db")
    assert [run["scenario"] for run in saved["runs"]][0] == "clear_both" and len(saved["runs"]) == 7
    for run in saved["runs"]:
        assert re.fullmatch(r"CHK-[0-9A-F]{8}", run["check_id"]) and run["passed"]
        assert f"http://localhost:3000/checks/{run['check_id']}" in result.stdout


def test_simulated_runs_post_only_to_the_demo_mock_ats(whole_matrix):
    tmp, _ = whole_matrix
    urls = (tmp / "ats_urls.txt").read_text().split()
    assert urls and set(urls) == {f"{DEMO_MOCK_ATS}/updates"}


def test_one_scenario_runs_alone(tmp_path):
    result = _run(tmp_path, "--scenario", "identity_mismatch")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "identity_mismatch (CHK-" in result.stdout and "1/1 scenarios passed" in result.stdout
    assert "clear_both" not in result.stdout


def test_a_scenario_or_all_is_required_and_unknown_names_are_refused(tmp_path):
    assert _run(tmp_path).returncode == 2
    assert _run(tmp_path, "--scenario", "nope").returncode == 2


def test_list_names_each_scenario_with_its_expected_outcome(tmp_path):
    result = _run(tmp_path, "--list")
    assert result.returncode == 0
    assert re.search(r"one_negative\s+high/concerning/REVIEW", result.stdout)
    assert not (tmp_path / "autopilot.db").exists()
