"""QA runs on its own temp SQLite file, simulated messaging, and a frozen clock. Nothing leaves the machine."""

import json
import os

import pytest

from app.db import init_db, reset_db

from .harness import ATS_POSTS, WED_10AM, Clock


@pytest.fixture(autouse=True)
def fresh_database(monkeypatch, tmp_path):
    assert os.environ["MESSAGING_MODE"] == "simulated"
    reset_db()
    url = f"sqlite:///{tmp_path / 'qa.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    init_db(url)
    monkeypatch.setenv("REFCHECK_NOW", WED_10AM.isoformat())
    ATS_POSTS.clear()

    class _Response:
        def raise_for_status(self):
            return None

    def fake_post(endpoint, json=None, **kwargs):
        ATS_POSTS.append({"endpoint": endpoint, "json": json})
        return _Response()

    monkeypatch.setattr("app.ats.httpx.post", fake_post)
    yield url
    reset_db()


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


@pytest.fixture
def qa(record_property):
    """Records the case for docs/QA_REPORT.md. Call it before asserting so a failure still shows the actual value."""

    def record(*, input, expected, actual):
        record_property("qa", json.dumps({"input": input, "expected": expected, "actual": actual}, default=str))

    return record
