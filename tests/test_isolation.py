"""Tests must not depend on, or change, anything outside the test process: the developer's .env, demo DB, or local servers."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ["OPENAI_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID", "VAPI_WEBHOOK_SECRET", "PUBLIC_BASE_URL"]

# Runs scripts/demo.py with ATS delivery stubbed, so a mock ATS on :8001 never receives test traffic.
# Each URL the demo would have posted to is appended to ATS_URL_LOG when that is set.
OFFLINE_DEMO = """
import httpx, os, runpy
class _Ok:
    def raise_for_status(self):
        return None
def _post(url, *args, **kwargs):
    if os.getenv("ATS_URL_LOG"):
        with open(os.environ["ATS_URL_LOG"], "a") as log:
            log.write(url + "\\n")
    return _Ok()
httpx.post = _post
runpy.run_path("scripts/demo.py", run_name="__main__")
"""
LIVE_MOCK_ATS = "http://127.0.0.1:8001"
DEMO_MOCK_ATS = "http://127.0.0.1:8011"


def test_developer_env_does_not_leak_into_tests():
    import app.main  # noqa: F401  (loads .env the way the app does)

    leaked = [name for name in SECRETS if os.environ.get(name)]
    assert leaked == []
    assert os.environ["STUCK_AFTER_SECONDS"] == "172800"
    assert os.environ["OPENAI_MODEL"] == "gpt-4o-mini"


def test_mock_ats_store_used_by_tests_is_outside_the_repo():
    from mock_ats.server import _store

    assert ROOT not in _store().resolve().parents


def test_demo_script_writes_only_its_own_database(tmp_path):
    shared = ROOT / "data" / "refcheck.db"
    before = shared.stat().st_mtime_ns if shared.exists() else None
    demo_db = tmp_path / "demo.db"
    env = {
        **os.environ,
        "MESSAGING_MODE": "live",
        "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
        "TWILIO_AUTH_TOKEN": "b" * 32,
        "TWILIO_FROM_NUMBER": "+12025550188",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'live.db'}",
        "DEMO_DATABASE": str(demo_db),
    }
    result = subprocess.run([sys.executable, "-c", OFFLINE_DEMO], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr

    assert not (tmp_path / "live.db").exists()
    assert (shared.stat().st_mtime_ns if shared.exists() else None) == before
    db = sqlite3.connect(demo_db)
    assert {row[0] for row in db.execute("select distinct status from messages where direction = 'outbound'")} == {"simulated"}
    assert {row[0] for row in db.execute("select distinct delivered from ats_outbox")} == {1}


def test_demo_script_never_posts_to_the_live_mock_ats(tmp_path):
    log = tmp_path / "ats_urls.txt"
    env = {**os.environ, "MOCK_ATS_URL": LIVE_MOCK_ATS, "DEMO_DATABASE": str(tmp_path / "demo.db"), "ATS_URL_LOG": str(log)}
    result = subprocess.run([sys.executable, "-c", OFFLINE_DEMO], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    urls = log.read_text().split()
    assert urls and set(urls) == {f"{DEMO_MOCK_ATS}/updates"}
    assert f"Mock ATS: {DEMO_MOCK_ATS}" in result.stdout


def test_e2e_runs_its_own_mock_ats_on_a_separate_port_and_store():
    config = (ROOT / "frontend" / "playwright.config.ts").read_text()
    assert "8001" not in config.replace("mock ATS (8001)", "")
    assert f'const MOCK_ATS = "{DEMO_MOCK_ATS}";' in config
    assert "MOCK_ATS_URL=${MOCK_ATS} " in config and "DEMO_MOCK_ATS_URL=${MOCK_ATS} " in config
    assert "mock_ats.server:app --port 8011" in config
    assert "MOCK_ATS_STORE=data/ats_updates.e2e.json" in config
    assert "${MOCK_ATS}/ats/clear" in config
    assert "NEXT_DIST_DIR=.next-e2e " in config
    assert 'distDir: process.env.NEXT_DIST_DIR || ".next"' in (ROOT / "frontend" / "next.config.ts").read_text()
    assert '".next-e2e/**"' in (ROOT / "frontend" / "eslint.config.mjs").read_text()
