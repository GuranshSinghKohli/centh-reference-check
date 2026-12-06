"""--live: a Vapi persona answers the interviewer's calls. Every Vapi, Twilio, and model call is faked here."""

import json

import pytest

from app import autopilot, autopilot_live
from app.scenarios import BY_NAME
from app.workflow import record_simulated_outcome

PERSONA_ID = "persona-number-id"


class _Response:
    def __init__(self, body=None):
        self.body = body or {}

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


@pytest.fixture
def vapi(monkeypatch, tmp_path):
    """Live settings with a fake Vapi API that records every request."""
    sent = []
    monkeypatch.setenv("MESSAGING_MODE", "live")
    monkeypatch.setenv("VAPI_API_KEY", "vapi-test")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "interviewer-number-id")
    monkeypatch.setenv("VAPI_PERSONA_PHONE_NUMBER_ID", PERSONA_ID)
    monkeypatch.setenv("AUTOPILOT_RUNS", str(tmp_path / "runs.json"))
    monkeypatch.setattr(autopilot_live.httpx, "get", lambda url, **kw: sent.append(("GET", url, None)) or _Response({"number": "+15555550199"}))
    monkeypatch.setattr(
        autopilot_live.httpx,
        "post",
        lambda url, **kw: sent.append(("POST", url, kw.get("json"))) or _Response({"id": f"assistant-{sum(1 for item in sent if item[1].endswith('/assistant'))}"}),
    )
    monkeypatch.setattr(autopilot_live.httpx, "patch", lambda url, **kw: sent.append(("PATCH", url, kw.get("json"))) or _Response())
    monkeypatch.setattr(autopilot_live.httpx, "delete", lambda url, **kw: sent.append(("DELETE", url, None)) or _Response())
    monkeypatch.setattr("app.channels.sms._twilio_send", lambda to, body: "SM-test")
    monkeypatch.setattr("app.workflow.place_call", lambda **kwargs: "vapi-call")
    return sent


def test_persona_prompt_carries_the_persona_lines_and_spelling():
    chris = BY_NAME["identity_mismatch"].chris
    prompt = autopilot_live.persona_prompt(chris, "Elena Park")
    assert "J, O, R, D, A, N, space, P, R, I, C, E" in prompt
    assert "S, A, I, N, T, space, L, U, K, E, S" in prompt
    negative = autopilot_live.persona_prompt(BY_NAME["one_negative"].chris, "Elena Park")
    assert "No. I would not rehire Elena." in negative and "medication double-check" in negative
    protected = autopilot_live.persona_prompt(BY_NAME["protected_info"].dana, "Elena Park")
    assert "medical leave" in protected and "unprompted" in protected


@pytest.mark.parametrize(
    "env, problem",
    [
        ({"MESSAGING_MODE": "simulated"}, "MESSAGING_MODE must be live"),
        ({"VAPI_PERSONA_PHONE_NUMBER_ID": ""}, "VAPI_PERSONA_PHONE_NUMBER_ID is not set"),
        ({"VAPI_PERSONA_PHONE_NUMBER_ID": "interviewer-number-id"}, "must differ from VAPI_PHONE_NUMBER_ID"),
        ({"TEST_PHONE": "+15555550111"}, "TEST_PHONE must be the persona number"),
    ],
)
def test_live_refuses_to_start_when_the_setup_is_wrong(vapi, monkeypatch, capsys, env, problem):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert autopilot.main(["--all", "--live", "--yes"]) == 2
    assert problem in capsys.readouterr().out
    assert not [item for item in vapi if item[0] != "GET"]


def test_live_warns_about_credits_and_sends_nothing_unless_confirmed(vapi, capsys):
    from sqlmodel import select

    from app.db import get_session
    from app.models import Check

    assert autopilot.main(["--all", "--live"], ask=lambda prompt: "no") == 1
    out = capsys.readouterr().out
    assert "WARNING: this places 14 real Vapi calls" in out and "Vapi credits" in out
    assert "Cancelled; nothing was sent." in out
    assert not [item for item in vapi if item[0] != "GET"]
    with get_session() as session:
        assert session.exec(select(Check)).all() == []


def test_live_run_gives_each_reference_its_persona_then_scores_the_check(vapi, monkeypatch, capsys):
    scenario = BY_NAME["one_negative"]
    personas = {persona.name: persona for persona in scenario.personas}

    def call_answered_by_persona(session, ref_id, *, timeout):
        from app.models import Reference

        ref = session.get(Reference, ref_id)
        record_simulated_outcome(session, ref_id, personas[ref.name])
        return session.get(Reference, ref_id).status

    monkeypatch.setattr(autopilot_live, "wait_for_reference", call_answered_by_persona)
    assert autopilot.main(["--scenario", "one_negative", "--live", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "one_negative (CHK-" in out and "1/1 scenarios passed (live)" in out
    created = [body for method, url, body in vapi if method == "POST" and url.endswith("/assistant")]
    prompts = [body["model"]["messages"][0]["content"] for body in created]
    assert prompts[0].startswith("You are Dana Cole") and prompts[1].startswith("You are Chris Hale")
    patches = [body["assistantId"] for method, url, body in vapi if method == "PATCH"]
    assert patches == ["assistant-1", None, "assistant-2", None]
    assert [url.rsplit("/", 1)[1] for method, url, _ in vapi if method == "DELETE"] == ["assistant-1", "assistant-2"]
    saved = json.loads((autopilot.runs_file()).read_text())
    assert saved["mode"] == "live" and saved["runs"][0]["passed"]


def test_live_skips_the_recorded_replay_scenarios(vapi, capsys):
    assert autopilot.main(["--scenario", "live_df033ae4", "--live"], ask=lambda prompt: "yes") == 2
    out = capsys.readouterr().out
    assert "Skipping live_df033ae4: a replay of a recorded call runs only in simulated mode." in out
    assert "WARNING" not in out
    assert not [item for item in vapi if item[0] != "GET"]
