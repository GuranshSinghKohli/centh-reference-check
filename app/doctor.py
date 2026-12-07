"""Config doctor: which live settings are present and plausible, and whether each service answers.

Secret values are never printed. Live checks are read-only GET requests.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import httpx

from app.urls import HEALTH_PATH, public_base_url, twilio_sms_webhook_url, vapi_webhook_url

OK, FAIL, WARN, INFO = "OK", "FAIL", "WARN", "INFO"

E164 = re.compile(r"^\+[1-9]\d{7,14}$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
TWILIO_SID = re.compile(r"^AC[0-9a-f]{32}$")
TWILIO_TOKEN = re.compile(r"^[0-9a-f]{32}$")
# 555-0100 through 555-0199 is reserved for fiction; nothing real answers there.
FICTIONAL_PHONE = re.compile(r"^\+1\d{3}5550[01]\d{2}$")
# Every stored time, stage duration and call slot comes from this machine's clock.
MAX_CLOCK_SKEW_SECONDS = 120


@dataclass
class Line:
    service: str
    status: str
    item: str
    detail: str = ""


def _masked(value: str) -> str:
    return f"set ({len(value)} chars)"


def _secret(lines: list[Line], service: str, env: Mapping[str, str], name: str, pattern: re.Pattern | None, hint: str, required: bool, min_length: int = 0) -> None:
    value = (env.get(name) or "").strip()
    if not value:
        lines.append(Line(service, FAIL if required else WARN, name, "missing" if required else "not set"))
        return
    if (pattern and not pattern.match(value)) or len(value) < min_length:
        lines.append(Line(service, FAIL if required else WARN, name, f"{_masked(value)}, but expected {hint}"))
        return
    lines.append(Line(service, OK, name, _masked(value)))


def config_report(env: Mapping[str, str]) -> list[Line]:
    mode = (env.get("MESSAGING_MODE") or "simulated").strip()
    live = mode == "live"
    lines: list[Line] = []

    if mode not in {"simulated", "live"}:
        lines.append(Line("General", FAIL, "MESSAGING_MODE", f"{mode!r}, expected simulated or live"))
    else:
        lines.append(Line("General", INFO, "MESSAGING_MODE", mode))
    test_phone = (env.get("TEST_PHONE") or "").strip()
    if not test_phone and not live:
        lines.append(Line("General", INFO, "TEST_PHONE", "not set, using +15555550199"))
    elif not E164.match(test_phone):
        lines.append(Line("General", FAIL, "TEST_PHONE", "missing or not in +15551234567 form"))
    elif FICTIONAL_PHONE.match(test_phone):
        lines.append(Line("General", FAIL if live else INFO, "TEST_PHONE", f"{test_phone} is a placeholder; set your own verified phone for live mode"))
    else:
        lines.append(Line("General", OK, "TEST_PHONE", test_phone))
    if live and (env.get("REFCHECK_NOW") or "").strip():
        lines.append(Line("General", FAIL, "REFCHECK_NOW", "set; live rows would be stamped with the fake test clock. Unset it."))

    _secret(lines, "OpenAI", env, "OPENAI_API_KEY", re.compile(r"^sk-\S{16,}$"), "a key starting with sk-", required=False)
    if not (env.get("OPENAI_API_KEY") or "").strip():
        lines[-1].detail = "not set: replies use the rule-based parser and calls go to needs review"
    model = (env.get("OPENAI_MODEL") or "").strip()
    lines.append(Line("OpenAI", OK if model else INFO, "OPENAI_MODEL", model or "not set, using gpt-4o-mini"))

    _secret(lines, "Twilio", env, "TWILIO_ACCOUNT_SID", TWILIO_SID, "AC followed by 32 hex characters", required=live)
    _secret(lines, "Twilio", env, "TWILIO_AUTH_TOKEN", TWILIO_TOKEN, "32 hex characters", required=live)
    from_number = (env.get("TWILIO_FROM_NUMBER") or "").strip()
    if not from_number:
        lines.append(Line("Twilio", FAIL if live else WARN, "TWILIO_FROM_NUMBER", "missing" if live else "not set"))
    elif not E164.match(from_number):
        lines.append(Line("Twilio", FAIL if live else WARN, "TWILIO_FROM_NUMBER", f"{from_number!r} is not in +15551234567 form"))
    else:
        lines.append(Line("Twilio", OK, "TWILIO_FROM_NUMBER", from_number))

    _secret(lines, "Vapi", env, "VAPI_API_KEY", UUID, "a UUID (the private key)", required=live)
    _secret(lines, "Vapi", env, "VAPI_PHONE_NUMBER_ID", UUID, "a UUID from the Vapi phone numbers page", required=live)
    _secret(lines, "Vapi", env, "VAPI_WEBHOOK_SECRET", None, "at least 16 characters", required=live, min_length=16)

    base = (env.get("PUBLIC_BASE_URL") or "").strip()
    parsed = urlparse(base)
    if not base:
        lines.append(Line("Public URL", FAIL if live else WARN, "PUBLIC_BASE_URL", "missing; set it to the ngrok https URL"))
    elif parsed.scheme != "https" or parsed.hostname in {"localhost", "127.0.0.1", None}:
        lines.append(Line("Public URL", FAIL if live else INFO, "PUBLIC_BASE_URL", f"{base} is not a public https URL; Twilio and Vapi cannot reach it"))
    else:
        lines.append(Line("Public URL", OK, "PUBLIC_BASE_URL", base))
    lines.append(Line("Public URL", INFO, "Twilio SMS webhook", twilio_sms_webhook_url(env)))
    lines.append(Line("Public URL", INFO, "Vapi server URL", vapi_webhook_url(env)))
    return lines


Get = Callable[..., httpx.Response]


def _call(get: Get, url: str, **kwargs) -> tuple[httpx.Response | None, str]:
    try:
        response = get(url, timeout=10, **kwargs)
    except httpx.HTTPError as exc:
        return None, f"{type(exc).__name__}: {exc}"[:200]
    if response.status_code >= 400:
        return response, f"HTTP {response.status_code}: {response.text[:200]}"
    return response, ""


def clock_skew(response: httpx.Response) -> float | None:
    """Seconds this machine's clock is ahead (+) or behind (-) the server that sent `response`."""
    try:
        server = parsedate_to_datetime(response.headers.get("date") or "")
    except (TypeError, ValueError):
        return None
    return (datetime.now(timezone.utc) - server).total_seconds()


def _clock_line(skew: float | None) -> Line:
    if skew is None:
        return Line("Twilio", INFO, "clock", "skipped, no server time in the response")
    if abs(skew) > MAX_CLOCK_SKEW_SECONDS:
        return Line("Twilio", FAIL, "clock", f"this machine is {_skew_words(skew)} Twilio's; every stored time would be off. Sync the system clock.")
    return Line("Twilio", OK, "clock", f"within {max(1, round(abs(skew)))}s of Twilio")


def _skew_words(skew: float) -> str:
    minutes, seconds = divmod(round(abs(skew)), 60)
    hours, minutes = divmod(minutes, 60)
    size = f"{hours}h {minutes:02d}m" if hours else f"{minutes}m {seconds:02d}s"
    return f"{size} {'ahead of' if skew > 0 else 'behind'}"


def clock_problem(env: Mapping[str, str], get: Get = httpx.get) -> str | None:
    """Why this machine's clock should not be trusted for a live run, or None. Asks Twilio for the time."""
    if (env.get("REFCHECK_NOW") or "").strip():
        return "REFCHECK_NOW is set, so every row would carry the fake test clock"
    sid = (env.get("TWILIO_ACCOUNT_SID") or "").strip()
    token = (env.get("TWILIO_AUTH_TOKEN") or "").strip()
    if not (sid and token):
        return None
    response, error = _call(get, f"https://api.twilio.com/2010-04-01/Accounts/{sid}.json", auth=(sid, token))
    skew = None if error else clock_skew(response)
    if skew is not None and abs(skew) > MAX_CLOCK_SKEW_SECONDS:
        return f"this machine's clock is {_skew_words(skew)} Twilio's"
    return None


def live_report(env: Mapping[str, str], get: Get = httpx.get) -> list[Line]:
    lines: list[Line] = []

    key = (env.get("OPENAI_API_KEY") or "").strip()
    model = (env.get("OPENAI_MODEL") or "gpt-4o-mini").strip()
    if key:
        _, error = _call(get, f"https://api.openai.com/v1/models/{model}", headers={"Authorization": f"Bearer {key}"})
        lines.append(Line("OpenAI", FAIL if error else OK, f"GET model {model}", error or "model is available to this key"))
    else:
        lines.append(Line("OpenAI", INFO, "live check", "skipped, no key"))

    sid = (env.get("TWILIO_ACCOUNT_SID") or "").strip()
    token = (env.get("TWILIO_AUTH_TOKEN") or "").strip()
    from_number = (env.get("TWILIO_FROM_NUMBER") or "").strip()
    if sid and token:
        api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}"
        response, error = _call(get, f"{api}.json", auth=(sid, token))
        if error:
            lines.append(Line("Twilio", FAIL, "GET account", error))
        else:
            account = response.json()
            kind = account.get("type", "unknown")
            lines.append(Line("Twilio", OK, "GET account", f"status {account.get('status')}, type {kind}"))
            lines.append(_clock_line(clock_skew(response)))
            if from_number:
                response, error = _call(get, f"{api}/IncomingPhoneNumbers.json", params={"PhoneNumber": from_number}, auth=(sid, token))
                numbers = [] if error else response.json().get("incoming_phone_numbers", [])
                if error or not numbers:
                    lines.append(Line("Twilio", FAIL, "TWILIO_FROM_NUMBER", error or f"{from_number} is not a number on this account"))
                else:
                    sms_url = numbers[0].get("sms_url") or "(none)"
                    expected = twilio_sms_webhook_url(env)
                    lines.append(Line("Twilio", OK if sms_url == expected else FAIL, "number SMS webhook", f"{sms_url}" + ("" if sms_url == expected else f", expected {expected}")))
            test_phone = (env.get("TEST_PHONE") or "").strip()
            if kind == "Trial" and test_phone:
                response, error = _call(get, f"{api}/OutgoingCallerIds.json", params={"PhoneNumber": test_phone}, auth=(sid, token))
                verified = not error and response.json().get("outgoing_caller_ids")
                lines.append(Line("Twilio", OK if verified else FAIL, "TEST_PHONE verified (trial)", "yes" if verified else (error or f"{test_phone} is not verified on this trial account")))
    else:
        lines.append(Line("Twilio", INFO, "live check", "skipped, no credentials"))

    vapi_key = (env.get("VAPI_API_KEY") or "").strip()
    phone_id = (env.get("VAPI_PHONE_NUMBER_ID") or "").strip()
    if vapi_key and phone_id:
        response, error = _call(get, f"https://api.vapi.ai/phone-number/{phone_id}", headers={"Authorization": f"Bearer {vapi_key}"})
        if error:
            lines.append(Line("Vapi", FAIL, "GET phone number", error))
        else:
            number = response.json()
            lines.append(Line("Vapi", OK, "GET phone number", f"{number.get('number') or number.get('name') or phone_id} via {number.get('provider', 'vapi')}"))
    else:
        lines.append(Line("Vapi", INFO, "live check", "skipped, no credentials"))

    base = public_base_url(env)
    if urlparse(base).scheme == "https":
        _, error = _call(get, base + HEALTH_PATH, headers={"ngrok-skip-browser-warning": "1"})
        lines.append(Line("Public URL", FAIL if error else OK, f"GET {HEALTH_PATH}", error or "the app answers through the tunnel"))
    else:
        lines.append(Line("Public URL", INFO, "live check", "skipped, not an https URL"))
    return lines


def render(lines: list[Line]) -> str:
    out = []
    service = None
    for line in lines:
        if line.service != service:
            service = line.service
            out.append(f"\n{service}")
        out.append(f"  [{line.status:4}] {line.item}: {line.detail}")
    return "\n".join(out).lstrip("\n")


def run(env: Mapping[str, str], *, live: bool | None = None, get: Get = httpx.get) -> tuple[str, int]:
    lines = config_report(env)
    if live is None:
        live = (env.get("MESSAGING_MODE") or "").strip() == "live"
    if live:
        lines += live_report(env, get)
    failed = any(line.status == FAIL for line in lines)
    return render(lines), 1 if failed else 0
