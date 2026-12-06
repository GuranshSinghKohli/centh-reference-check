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


# ---- Readable inbox ----

VMS = {
    "vendor": "centh",
    "workerId": "CAN-1001",
    "workerName": "Elena Park",
    "assignmentStatus": "references_complete",
    "compliance": {"referenceCheck": {"recommendation": "clear", "sourceConfidence": "high", "candidateSignal": "positive", "supervisorConfirmed": True, "checkId": "CHK-0A1B2C3D"}},
    "comments": "Elena Park finished reference checks with a clear recommendation.",
    "event": "completed",
}
NAMED_BULLHORN = {**BULLHORN, "firstName": "Marcus", "lastName": "Lee", "customText1": "review", "customText2": "low", "customText3": "mixed", "comments": "Needs a <b>look</b>"}


def _cards(client, query=""):
    import re

    page = client.get("/" + (f"?q={query}" if query else "")).text
    return page, re.findall(r"<article class=\"card\".*?</article>", page, re.S)


def test_bullhorn_update_reads_as_a_card(store, monkeypatch):
    monkeypatch.setenv("DASHBOARD_URL", "http://localhost:3000")
    client = TestClient(app)
    client.post("/updates", json=NAMED_BULLHORN)
    _, (card,) = _cards(client)
    assert "Bullhorn" in card and "Marcus Lee" in card and "CAN-1004" in card
    assert "Needs review" in card
    assert "Result: review" in card and "Source: low" in card and "Signal: mixed" in card
    assert '<time class="when" datetime="20' in card and " UTC</time>" in card
    assert 'href="http://localhost:3000/checks/CHK-E7AAECBF"' in card
    assert "<details>" in card and "<summary>Raw JSON</summary>" in card and "&quot;customText1&quot;" in card
    assert "<b>look</b>" not in card and "&lt;b&gt;look&lt;/b&gt;" in card


def test_vms_update_reads_its_nested_reference_check(store):
    client = TestClient(app)
    client.post("/updates", json=VMS)
    _, (card,) = _cards(client)
    assert "VMS" in card and "Elena Park" in card and "CAN-1001" in card and "Completed" in card
    assert "Result: clear" in card and "Source: high" in card and "Signal: positive" in card
    assert "/checks/CHK-0A1B2C3D" in card


def test_update_without_scores_or_name_still_reads(store):
    client = TestClient(app)
    client.post("/updates", json={**BULLHORN, "comments": "not_enough_references"})
    _, (card,) = _cards(client)
    assert "<h2>CAN-1004</h2>" in card and "Result: none" in card
    assert '<p class="comments">Not enough references</p>' in card


def test_cards_are_newest_first(store):
    client = TestClient(app)
    client.post("/updates", json=VMS)
    client.post("/updates", json=NAMED_BULLHORN)
    _, cards = _cards(client)
    assert "Marcus Lee" in cards[0] and "Elena Park" in cards[1]


@pytest.mark.parametrize("query", ["CAN-1001", "elena", "chk-0a1b"])
def test_filter_by_candidate_name_id_or_check(store, query):
    client = TestClient(app)
    client.post("/updates", json=VMS)
    client.post("/updates", json=NAMED_BULLHORN)
    page, cards = _cards(client, query)
    assert len(cards) == 1 and "Elena Park" in cards[0]
    assert "Showing 1 of 2" in page
    assert f'value="{query}"' in page


def test_filter_with_no_match_says_so(store):
    client = TestClient(app)
    client.post("/updates", json=VMS)
    page, cards = _cards(client, "CAN-9999")
    assert cards == [] and "No updates match" in page


def test_updates_saved_before_receipt_times_still_show(store):
    store.write_text(json.dumps([VMS]))
    _, (card,) = _cards(TestClient(app))
    assert "Elena Park" in card and "Received before times were recorded" in card


def test_engine_payloads_carry_the_candidate_name():
    from app.ats import build_payload
    from app.client_config import load_client
    from app.models import Candidate, Check

    candidate = Candidate(candidate_id="CAN-1001", first_name="Elena", last_name="Park")
    check = Check(check_id="CHK-0A1B2C3D", client_id="sunrise_staffing", candidate_id="CAN-1001", state="completed")
    bullhorn = build_payload(load_client("sunrise_staffing"), check, candidate)
    assert (bullhorn["firstName"], bullhorn["lastName"]) == ("Elena", "Park")
    vms = build_payload(load_client("metro_health_vms"), check, candidate)
    assert vms["workerName"] == "Elena Park"


def test_ats_endpoint_comes_from_the_client_file_unless_mock_ats_url_is_set(monkeypatch):
    from app.ats import ats_endpoint
    from app.client_config import load_client

    sunrise = load_client("sunrise_staffing")
    monkeypatch.setenv("MOCK_ATS_URL", "")
    assert ats_endpoint(sunrise) == sunrise.ats.endpoint == "http://127.0.0.1:8001/updates"
    monkeypatch.setenv("MOCK_ATS_URL", "http://127.0.0.1:8011/")
    assert ats_endpoint(sunrise) == "http://127.0.0.1:8011/updates"


def test_delivery_and_retries_go_to_mock_ats_url(monkeypatch):
    from sqlmodel import select

    from app.db import get_session
    from app.models import AtsOutbox
    from app.workflow import run_due
    from tests.test_api import _finish

    monkeypatch.setenv("MOCK_ATS_URL", "http://127.0.0.1:8011")
    posted = []

    def refuse(url, **kwargs):
        posted.append(url)
        raise ConnectionError("refused")

    monkeypatch.setattr("app.ats.httpx.post", refuse)
    _finish("CAN-1001", "strong")
    with get_session() as session:
        run_due(session)
        assert session.exec(select(AtsOutbox)).one().attempts == 2
    assert posted == ["http://127.0.0.1:8011/updates"] * 2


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
    assert reset_live_demo.clear_mock_ats() == 0
    assert posted == ["http://127.0.0.1:8001/ats/clear"]


def test_reset_live_demo_reports_an_unreachable_mock_ats(monkeypatch, capsys):
    from scripts import reset_live_demo

    def refuse(url, **kwargs):
        raise reset_live_demo.httpx.ConnectError("refused")

    monkeypatch.setattr(reset_live_demo.httpx, "post", refuse)
    monkeypatch.setenv("MOCK_ATS_URL", "")
    assert reset_live_demo.clear_mock_ats() == 1
    assert "http://127.0.0.1:8001" in capsys.readouterr().out


# ---- Card header: name · ID ----


def test_card_header_reads_name_dot_candidate_id(store):
    client = TestClient(app)
    client.post("/updates", json={**BULLHORN, "firstName": "Jordan", "lastName": "Ellis"})
    _, (card,) = _cards(client)
    assert "<h2>Jordan Ellis · CAN-1004</h2>" in card


def test_an_older_update_without_a_name_borrows_it_from_another_update_for_the_same_candidate(store):
    client = TestClient(app)
    client.post("/updates", json=BULLHORN)
    client.post("/updates", json={**BULLHORN, "firstName": "Jordan", "lastName": "Ellis", "event": "completed"})
    _, cards = _cards(client)
    assert all("<h2>Jordan Ellis · CAN-1004</h2>" in card for card in cards) and len(cards) == 2
    _, found = _cards(client, "Jordan")
    assert len(found) == 2
