"""Place a Vapi call and read an end-of-call webhook."""

from __future__ import annotations

import os

import httpx

from app.client_config import ClientConfig
from app.voice.prompt import build_assistant_prompt, first_message


def place_call(
    *,
    config: ClientConfig,
    candidate_name: str,
    reference_name: str,
    attempt_id: int,
) -> str:
    phone_id = os.environ["VAPI_PHONE_NUMBER_ID"]
    base = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    payload = {
        "phoneNumberId": phone_id,
        "customer": {"number": os.getenv("TEST_PHONE", "+15555550199")},
        "assistant": {
            "firstMessage": first_message(config, reference_name),
            "model": {
                "provider": "openai",
                "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                "messages": [
                    {
                        "role": "system",
                        "content": build_assistant_prompt(
                            config,
                            candidate_name=candidate_name,
                            reference_name=reference_name,
                        ),
                    }
                ],
            },
            "serverUrl": f"{base}/webhooks/vapi",
            "serverUrlSecret": os.environ["VAPI_WEBHOOK_SECRET"],
            "metadata": {"attempt_id": attempt_id},
        },
    }
    response = httpx.post(
        "https://api.vapi.ai/call",
        headers={"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"},
        json=payload,
        timeout=20,
    )
    response.raise_for_status()
    body = response.json()
    return body.get("id") or body["call"]["id"]


def parse_end_of_call(payload: dict) -> dict | None:
    message = payload.get("message") or payload
    event_type = message.get("type") or payload.get("type")
    if event_type not in {None, "end-of-call-report"}:
        return None
    call = message.get("call") or payload.get("call") or {}
    call_id = call.get("id") or message.get("callId")
    if not call_id and event_type != "end-of-call-report":
        return None
    raw_messages = (
        (message.get("artifact") or {}).get("messages")
        or message.get("messages")
        or []
    )
    transcript = []
    for item in raw_messages:
        role = item.get("role") or ""
        speaker = "agent" if role in {"bot", "assistant", "system"} else "reference"
        text = item.get("message") or item.get("content") or item.get("text") or ""
        if not text or role == "system":
            continue
        seconds = item.get("secondsFromStart")
        if seconds is None:
            seconds = item.get("time") or 0
        transcript.append({"t_seconds": float(seconds), "speaker": speaker, "text": text})
    if not transcript and message.get("transcript"):
        transcript.append({"t_seconds": 0.0, "speaker": "reference", "text": message["transcript"]})
    return {
        "vapi_call_id": call_id,
        "ended_reason": message.get("endedReason") or "completed",
        "transcript": transcript,
        "attempt_id": (call.get("metadata") or message.get("metadata") or {}).get("attempt_id"),
    }
