"""Place a Vapi call and read an end-of-call webhook."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx

from app.channels.sms import test_phone
from app.client_config import ClientConfig
from app.models import validate_transcript
from app.urls import vapi_webhook_url
from app.voice.prompt import Resume, build_assistant_prompt, first_message

VAPI_CALL_URL = "https://api.vapi.ai/call"
CALL_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def payloads_dir() -> Path:
    """Where VAPI_CAPTURE_PAYLOADS=1 keeps raw webhook payloads (git-ignored, they hold unredacted transcripts)."""
    return Path(os.getenv("VAPI_PAYLOADS_DIR") or Path("data") / "vapi_payloads")


def original_transcript(call_id: str | None) -> tuple[list[dict], str] | None:
    """The transcript exactly as Vapi delivered it, before redaction: a captured payload, else the Vapi API."""
    if not call_id or not CALL_ID.fullmatch(call_id):
        return None
    folder = payloads_dir()
    if folder.is_dir():
        for path in sorted(folder.glob("*-end-of-call-report.json"), reverse=True):
            raw = path.read_text()
            if call_id not in raw:
                continue
            parsed = parse_end_of_call(json.loads(raw))
            if parsed and parsed["vapi_call_id"] == call_id and parsed["transcript"]:
                return parsed["transcript"], "captured end-of-call payload"
    if not os.getenv("VAPI_API_KEY") or os.getenv("MESSAGING_MODE") != "live":
        return None
    try:
        response = httpx.get(f"{VAPI_CALL_URL}/{call_id}", headers={"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"}, timeout=10)
        response.raise_for_status()
        call = response.json()
    except Exception:
        return None
    parsed = parse_end_of_call({"message": {"type": "end-of-call-report", "call": {"id": call_id}, "artifact": call.get("artifact") or {}, "messages": call.get("messages") or []}})
    return (parsed["transcript"], "Vapi API") if parsed and parsed["transcript"] else None

NO_ANSWER_REASONS = {
    "customer-did-not-answer",
    "customer-busy",
    "customer-did-not-give-microphone-permission",
    "twilio-failed-to-connect-call",
    "vonage-failed-to-connect-call",
    "silence-timed-out",
}
# Endings that cut off a reference who had started talking; the call resumes instead of counting as no answer.
INTERRUPT_REASONS = {"silence-timed-out", "customer-ended-call"}
CLOSING = re.compile(r"\b(goodbye|good bye|bye now|thank you for your time|that is everything|that's everything|have a (good|great|nice) (day|evening|night))\b", re.I)


class VapiError(Exception):
    pass


# The same words on every call, so they never carry a claim. On CHK-87A69062 "I was her charge nurse, her supervisor"
# came out as "I was on time to provide you".
SUPERVISION_TERMS = ["charge nurse", "supervisor", "supervised", "med-surg", "rehire"]


def transcriber_config(hints: list[str]) -> dict:
    """Boost proper nouns and the supervision words where the transcriber supports it.

    Hints must never carry claimed titles or dates.
    """
    provider = os.getenv("VAPI_TRANSCRIBER_PROVIDER") or "deepgram"
    model = os.getenv("VAPI_TRANSCRIBER_MODEL") or ("nova-3" if provider == "deepgram" else "")
    config = {"provider": provider, "model": model, "language": "en"}
    phrases = list(dict.fromkeys(hint.strip() for hint in [*hints, *SUPERVISION_TERMS] if hint and hint.strip()))
    if provider != "deepgram" or not phrases:
        return config
    if model.startswith(("nova-3", "flux")):
        config["keyterm"] = phrases
    else:
        # Older Deepgram models boost single words only.
        words = re.findall(r"[A-Za-z0-9]+", " ".join(phrases))
        config["keywords"] = [f"{word}:2" for word in dict.fromkeys(words) if len(word) > 1]
    return config


def build_call_payload(
    *,
    system_prompt: str,
    opening: str,
    metadata: dict,
    max_duration_seconds: int = 600,
    transcriber_hints: list[str] | None = None,
) -> dict:
    """A transient assistant; nothing is saved in the Vapi dashboard."""
    return {
        "phoneNumberId": os.environ["VAPI_PHONE_NUMBER_ID"],
        "customer": {"number": test_phone()},
        "assistant": {
            "firstMessage": opening,
            "model": {
                "provider": "openai",
                "model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
                "messages": [{"role": "system", "content": system_prompt}],
            },
            "transcriber": transcriber_config(transcriber_hints or []),
            "voicemailDetection": voicemail_detection(),
            "startSpeakingPlan": start_speaking_plan(),
            "stopSpeakingPlan": stop_speaking_plan(),
            "messagePlan": idle_message_plan(),
            "silenceTimeoutSeconds": _bounded("VAPI_SILENCE_TIMEOUT_SECONDS", 60, 10, 3600),
            "server": {"url": vapi_webhook_url(), "secret": os.environ["VAPI_WEBHOOK_SECRET"]},
            "serverMessages": ["end-of-call-report"],
            "endCallFunctionEnabled": True,
            "maxDurationSeconds": max_duration_seconds,
            "metadata": metadata,
        },
    }


def create_call(payload: dict) -> str:
    try:
        response = httpx.post(
            VAPI_CALL_URL,
            headers={"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"},
            json=payload,
            timeout=20,
        )
    except httpx.HTTPError as exc:
        raise VapiError(f"{type(exc).__name__}: {exc}") from exc
    if response.status_code >= 400:
        raise VapiError(f"HTTP {response.status_code}: {response.text[:300]}")
    body = response.json()
    call_id = body.get("id") or (body.get("call") or {}).get("id")
    if not call_id:
        raise VapiError(f"no call id in response: {str(body)[:200]}")
    return call_id


def place_call(
    *,
    config: ClientConfig,
    candidate_name: str,
    reference_name: str,
    attempt_id: int,
    organization: str | None = None,
    resume: Resume | None = None,
) -> str:
    payload = build_call_payload(
        system_prompt=build_assistant_prompt(config, candidate_name=candidate_name, reference_name=reference_name, resume=resume),
        opening=first_message(config, reference_name, candidate_name, resumed=resume is not None),
        metadata={"attempt_id": attempt_id},
        # The organization helps the transcriber only; the agent's prompt never sees it.
        transcriber_hints=[candidate_name, reference_name, organization or "", config.display_name],
    )
    return create_call(payload)


VOICEMAIL_GREETING = re.compile(
    r"leave (me )?(a|your) (message|name)|after the (tone|beep)|at the tone|record your message|finished recording|"
    r"voice ?mail|mailbox|(can't|cannot|unable to) (take|answer|come to) (your|the|my) (call|phone)|"
    r"not available|is unavailable|you have reached|you've reached|please hang up|press (pound|star|\d)",
    re.I,
)


WRONG_PERSON = re.compile(
    r"wrong (number|person)|(no one|nobody|no-one) (here |by |with |named )|you('ve| have) (got )?the wrong|"
    r"(doesn't|does not|don't|do not) (live|work) here|never heard of",
    re.I,
)


def wrong_person(transcript: list[dict], reference_name: str) -> bool:
    """Only the first two replies count: later in an interview these phrases describe something else."""
    first = (reference_name.split() or [""])[0]
    not_them = re.compile(rf"\b(?:(?:i'm|i am|this is|it's|it is) not|this isn't|it isn't) {re.escape(first)}\b", re.I)
    replies = [line["text"] for line in transcript if line["speaker"] == "reference"][:2]
    return any(WRONG_PERSON.search(text) or (first and not_them.search(text)) for text in replies)


def call_outcome(ended_reason: str, transcript: list[dict]) -> str:
    """completed, interrupted, voicemail, or no_answer. A call where the reference never spoke is not an interview."""
    reason = (ended_reason or "").lower()
    if "voicemail" in reason:
        return "voicemail"
    heard = [line["text"] for line in transcript if line["speaker"] == "reference"]
    human = heard and not all(VOICEMAIL_GREETING.search(text) for text in heard)
    if reason in INTERRUPT_REASONS and human:
        closed = any(CLOSING.search(line["text"]) for line in transcript if line["speaker"] == "agent")
        return "completed" if closed else "interrupted"
    if reason in NO_ANSWER_REASONS or "failed-to-connect" in reason:
        return "no_answer"
    if not heard:
        return "no_answer"
    if all(VOICEMAIL_GREETING.search(text) for text in heard):
        return "voicemail"
    return "completed"


# JavaScript regex (Vapi evaluates it with RegExp.test): speech that ends in a word or comma, not ". ? !" or a digit.
UNFINISHED_SPEECH = r"[A-Za-z,]\s*$"


def _seconds(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, "").strip())
    except ValueError:
        return default
    return value if value >= 0 else default


def start_speaking_plan() -> dict:
    """Patient turn-taking: references pause mid-answer, and cutting them off loses the example we need."""
    no_punctuation = _seconds("VAPI_NO_PUNCTUATION_WAIT_SECONDS", 1.8)
    plan = {
        "waitSeconds": _seconds("VAPI_WAIT_SECONDS", 0.8),
        "transcriptionEndpointingPlan": {
            "onPunctuationSeconds": 0.5,
            "onNoPunctuationSeconds": no_punctuation,
            "onNumberSeconds": 1.0,
        },
        # Custom rules outrank smart endpointing, so the no-punctuation wait holds even with LiveKit on.
        "customEndpointingRules": [{"type": "customer", "regex": UNFINISHED_SPEECH, "timeoutSeconds": no_punctuation}],
    }
    smart = (os.getenv("VAPI_SMART_ENDPOINTING") or "livekit").strip().lower()
    if smart == "livekit":
        plan["smartEndpointingPlan"] = {"provider": "livekit", "waitFunction": os.getenv("VAPI_LIVEKIT_WAIT_FUNCTION") or "200 + 4000 * x"}
    elif smart == "vapi":
        plan["smartEndpointingPlan"] = {"provider": "vapi"}
    return plan


def _bounded(name: str, default: float, low: float, high: float) -> float:
    """Vapi rejects the whole call when a value is outside its range, so clamp instead."""
    raw = (os.getenv(name) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return default
    return min(max(value, low), high)


def idle_message_plan() -> dict:
    """After a reference goes quiet, check in instead of sitting silent until the call times out."""
    return {
        "idleMessages": ["Are you still there?"],
        "idleTimeoutSeconds": _bounded("VAPI_IDLE_TIMEOUT_SECONDS", 6, 5, 60),
        "idleMessageMaxSpokenCount": 3,
        "idleMessageResetCountOnUserSpeechEnabled": True,
    }


def stop_speaking_plan() -> dict:
    """Stop talking as soon as the reference starts; 'okay' and 'mm-hmm' never interrupt (Vapi's defaults)."""
    return {"numWords": 0, "voiceSeconds": 0.2, "backoffSeconds": 1.0}


def voicemail_detection() -> dict | str:
    """Off by default: in live tests it hung up on real people. When on, no voicemailMessage is set,
    so the agent never speaks to a machine and Vapi ends the call as 'voicemail'."""
    provider = (os.getenv("VAPI_VOICEMAIL_DETECTION") or "off").strip().lower()
    if provider == "off":
        return "off"
    if provider in {"on", "vapi"}:
        return {"provider": "vapi", "backoffPlan": {"startAtSeconds": 2, "frequencySeconds": 2.5, "maxRetries": 5}}
    return {"provider": provider, "type": "transcript"}


def parse_end_of_call(payload: dict) -> dict | None:
    """None for every message type except end-of-call-report."""
    message = payload.get("message") or payload
    if message.get("type") != "end-of-call-report":
        return None
    call = message.get("call") or {}
    raw_messages = (message.get("artifact") or {}).get("messages") or message.get("messages") or []
    transcript = []
    for item in raw_messages:
        role = item.get("role")
        if role not in {"bot", "assistant", "user"}:
            continue
        text = (item.get("message") or item.get("content") or "").strip()
        if not text:
            continue
        transcript.append(
            {
                "t_seconds": float(item.get("secondsFromStart") or 0.0),
                "speaker": "reference" if role == "user" else "agent",
                "text": text,
            }
        )
    transcript = validate_transcript(transcript)
    ended_reason = message.get("endedReason") or "unknown"
    metadata = (message.get("assistant") or {}).get("metadata") or (call.get("assistant") or {}).get("metadata") or call.get("metadata") or {}
    return {
        "vapi_call_id": call.get("id") or message.get("callId"),
        "vapi_ended_reason": ended_reason,
        "outcome": call_outcome(ended_reason, transcript),
        "transcript": transcript,
        "attempt_id": metadata.get("attempt_id"),
    }
