"""E. Report and ATS: outbox retries, payload shape per client, and re-score updates."""

import pytest
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.llm import InterviewExtract
from app.models import AtsOutbox, Check, Event
from app.workflow import record_simulated_outcome, rescore_check, run_due

from .harness import ATS_POSTS, contacted


def _completed(session, client_id="sunrise_staffing"):
    check, refs = contacted(session, client_id)
    for ref in refs.values():
        record_simulated_outcome(session, ref.ref_id, "strong")
    session.expire_all()
    return session.get(Check, check.check_id)


def _outbox(session, check_id):
    return list(session.exec(select(AtsOutbox).where(AtsOutbox.check_id == check_id).order_by(AtsOutbox.id)).all())


def test_ats_down_retries_then_delivers_exactly_once(qa, monkeypatch):
    calls = {"n": 0}

    class _Response:
        def __init__(self, status):
            self.status = status

        def raise_for_status(self):
            if self.status >= 400:
                raise RuntimeError(f"HTTP {self.status}")

    def flaky_post(endpoint, json=None, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            return _Response(500)
        ATS_POSTS.append({"endpoint": endpoint, "json": json})
        return _Response(200)

    monkeypatch.setattr("app.ats.httpx.post", flaky_post)
    with get_session() as session:
        check = _completed(session)
        for _ in range(4):
            run_due(session)
        session.expire_all()
        rows = _outbox(session, check.check_id)
        delivered = session.exec(select(Event).where(Event.check_id == check.check_id, Event.type == "ats_delivered")).all()
        qa(
            input="check completes while the mock ATS returns 500 twice; scheduler ticks 4 times",
            expected="one outbox row, delivered on attempt 3; exactly one successful POST",
            actual=f"{len(rows)} row(s); delivered {[r.delivered for r in rows]}; attempts {[r.attempts for r in rows]}; POSTs tried {calls['n']}, succeeded {len(ATS_POSTS)}; ats_delivered events {len(delivered)}",
        )
        assert len(rows) == 1 and rows[0].delivered and rows[0].attempts == 3
        assert len(ATS_POSTS) == 1 and calls["n"] == 3 and len(delivered) == 1


SHAPES = [
    ("sunrise_staffing", {"entity", "id", "firstName", "lastName", "status", "customText1", "customText2", "customText3", "comments", "checkId", "event"}),
    ("metro_health_vms", {"vendor", "workerId", "workerName", "assignmentStatus", "compliance", "comments", "event"}),
]


@pytest.mark.parametrize("client_id,keys", SHAPES, ids=["Sunrise (Bullhorn)", "Metro (VMS)"])
def test_payload_shape_matches_the_client_config(qa, client_id, keys):
    config = load_client(client_id)
    with get_session() as session:
        check = _completed(session, client_id)
        payload = ATS_POSTS[-1]["json"] if ATS_POSTS else {}
        endpoint = ATS_POSTS[-1]["endpoint"] if ATS_POSTS else None
        qa(
            input=f"{client_id} check completes (ats.type {config.ats.type})",
            expected=f"POST to …/updates with keys {sorted(keys)}",
            actual=f"POST to {endpoint} with keys {sorted(payload)}",
        )
        assert check.state == "completed" and set(payload) == keys and endpoint.endswith("/updates")
        if config.ats.type == "bullhorn":
            assert payload["id"] == "CAN-1001" and payload["status"] == "Reference Check Complete" and payload["checkId"] == check.check_id
        else:
            assert payload["workerId"] == "CAN-1001" and payload["assignmentStatus"] == "references_complete"
            assert payload["compliance"]["referenceCheck"]["checkId"] == check.check_id


def test_rescore_sends_an_update_not_a_duplicate(qa, monkeypatch):
    with get_session() as session:
        check = _completed(session)
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setattr("app.workflow.detect_redactions", lambda transcript, **kwargs: [])
        monkeypatch.setattr("app.workflow.draft_narrative", lambda *args, **kwargs: "")
        monkeypatch.setattr(
            "app.llm.extract_interview_llm",
            lambda transcript, ids: InterviewExtract(relationship_confirmed=True, would_rehire="hesitant", answers={"rehire": "I guess so.", "reliability": "Fine."}),
        )
        rescore_check(session, check.check_id)
        session.expire_all()
        rows = _outbox(session, check.check_id)
        first, second = (ATS_POSTS + [{}, {}])[:2]
        first, second = first.get("json", {}), second.get("json", {})
        qa(
            input="completed Sunrise check is re-scored by the operator",
            expected="two POSTs; the first has no update marker, the second is marked update=true; each row delivered once",
            actual=f"{len(ATS_POSTS)} POSTs; update markers {[first.get('update'), second.get('update')]}; rows {[(r.delivered, r.attempts) for r in rows]}",
        )
        assert len(ATS_POSTS) == 2 and "update" not in first and second.get("update") is True
        assert [(r.delivered, r.attempts) for r in rows] == [(True, 1), (True, 1)]
