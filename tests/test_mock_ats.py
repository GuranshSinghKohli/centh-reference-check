"""Mock ATS inbox: store, clear, and the reset script that clears it before a live demo."""

import json

import pytest
from fastapi.testclient import TestClient

from mock_ats.server import app

BULLHORN = {"entity": "Candidate", "id": "CAN-1004", "status": "Reference Check Needs Review", "checkId": "CHK-E7AAECBF", "event": "needs_review"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "ats_updates.json"
    monkeypatch.setenv("MOCK_ATS_STORE", str(path))
    return path


def test_updates_land_in_the_configured_store(store):
    client = TestClient(app)
    assert client.post("/updates", json=BULLHORN).json()["received"] == 1
    assert json.loads(store.read_text())[0]["payload"] == BULLHORN


def test_clear_empties_the_inbox(store):
    client = TestClient(app)
    client.post("/updates", json=BULLHORN)
    client.post("/updates", json=BULLHORN)
    assert client.post("/ats/clear").json() == {"ok": True, "cleared": 2}
    assert json.loads(store.read_text()) == []
    assert "No updates yet." in client.get("/").text


def test_clear_button_posts_to_the_endpoint_and_returns_to_the_inbox(store):
    client = TestClient(app)
    client.post("/updates", json=BULLHORN)
    page = client.get("/").text
    assert 'action="/ats/clear"' in page and "Clear inbox" in page
    response = client.post("/ats/clear", data={"next": "/"}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert json.loads(store.read_text()) == []


def test_reset_live_demo_clears_the_mock_ats(monkeypatch):
    from scripts import reset_live_demo

    posted = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True, "cleared": 3}

    monkeypatch.setattr(reset_live_demo.httpx, "post", lambda url, **kwargs: posted.append(url) or Response())
    monkeypatch.setenv("MOCK_ATS_URL", "http://127.0.0.1:8001")
    assert reset_live_demo.main() == 0
    assert posted == ["http://127.0.0.1:8001/ats/clear"]


def test_reset_live_demo_reports_an_unreachable_mock_ats(monkeypatch, capsys):
    from scripts import reset_live_demo

    def refuse(url, **kwargs):
        raise reset_live_demo.httpx.ConnectError("refused")

    monkeypatch.setattr(reset_live_demo.httpx, "post", refuse)
    monkeypatch.setenv("MOCK_ATS_URL", "")
    assert reset_live_demo.main() == 1
    assert "http://127.0.0.1:8001" in capsys.readouterr().out
