"""Public webhook URLs. Twilio and Vapi call these through the ngrok tunnel."""

from __future__ import annotations

import os
from collections.abc import Mapping

TWILIO_SMS_PATH = "/webhooks/twilio/sms"
VAPI_PATH = "/webhooks/vapi"
HEALTH_PATH = "/healthz"


def public_base_url(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return (env.get("PUBLIC_BASE_URL") or "http://localhost:8000").rstrip("/")


def twilio_sms_webhook_url(env: Mapping[str, str] | None = None) -> str:
    return public_base_url(env) + TWILIO_SMS_PATH


def vapi_webhook_url(env: Mapping[str, str] | None = None) -> str:
    return public_base_url(env) + VAPI_PATH
