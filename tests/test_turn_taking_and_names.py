"""Turn-taking settings and deterministic name spelling for live calls."""

import pytest

from app.client_config import load_client
from app.voice.prompt import build_assistant_prompt

SUNRISE = load_client("sunrise_staffing")


def _payload(monkeypatch, **env):
    from app.voice.vapi import build_call_payload

    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "phone-id")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.invalid")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return build_call_payload(system_prompt="p", opening="o", metadata={})["assistant"]


def _prompt():
    return build_assistant_prompt(SUNRISE, candidate_name="Elena Park", reference_name="Dana Cole")


# ---- 1. Turn-taking ----


def test_payload_waits_before_speaking_with_defaults(monkeypatch):
    for key in ("VAPI_WAIT_SECONDS", "VAPI_NO_PUNCTUATION_WAIT_SECONDS", "VAPI_SMART_ENDPOINTING"):
        monkeypatch.delenv(key, raising=False)
    plan = _payload(monkeypatch)["startSpeakingPlan"]
    assert plan["waitSeconds"] == 2.0
    assert plan["transcriptionEndpointingPlan"]["onNoPunctuationSeconds"] == 3.0
    assert plan["smartEndpointingPlan"]["provider"] == "livekit"
    rule = plan["customEndpointingRules"][0]
    assert rule["type"] == "customer" and rule["timeoutSeconds"] == 3.0


def test_payload_turn_taking_comes_from_env(monkeypatch):
    plan = _payload(monkeypatch, VAPI_WAIT_SECONDS="2.5", VAPI_NO_PUNCTUATION_WAIT_SECONDS="4", VAPI_SMART_ENDPOINTING="off")["startSpeakingPlan"]
    assert plan["waitSeconds"] == 2.5
    assert plan["transcriptionEndpointingPlan"]["onNoPunctuationSeconds"] == 4.0
    assert plan["customEndpointingRules"][0]["timeoutSeconds"] == 4.0
    assert "smartEndpointingPlan" not in plan


def test_bad_turn_taking_values_fall_back_to_defaults(monkeypatch):
    plan = _payload(monkeypatch, VAPI_WAIT_SECONDS="soon", VAPI_NO_PUNCTUATION_WAIT_SECONDS="-1")["startSpeakingPlan"]
    assert plan["waitSeconds"] == 2.0
    assert plan["transcriptionEndpointingPlan"]["onNoPunctuationSeconds"] == 3.0


def test_unpunctuated_speech_rule_matches_only_unfinished_answers():
    import re

    from app.voice.vapi import UNFINISHED_SPEECH

    pattern = re.compile(UNFINISHED_SPEECH)
    assert pattern.search("she worked with me on")
    assert pattern.search("um, I think it was ")
    assert not pattern.search("She was reliable.")
    assert not pattern.search("Was she reliable?")
    assert not pattern.search("from 2024 to 2025")


def test_assistant_stops_speaking_when_the_reference_talks(monkeypatch):
    stop = _payload(monkeypatch)["stopSpeakingPlan"]
    assert stop["numWords"] == 0
    assert stop["voiceSeconds"] <= 0.3
    assert stop["backoffSeconds"] >= 1


def test_prompt_tells_the_agent_to_wait_for_unfinished_answers():
    prompt = _prompt()
    assert "Take your time" in prompt
    assert "never move to the next question until the current one is answered" in prompt.lower()
