"""Turn a captured Vapi webhook payload into a test fixture with no personal data."""

from __future__ import annotations

import re
from typing import Any

FIXTURE_PHONE = "+15555550199"
FIXTURE_EMAIL = "reference@example.invalid"
FIXTURE_URL = "https://example.invalid/redacted"
FIXTURE_ORG_ID = "3c1f8a2e-5b6d-4e7f-9a0b-1c2d3e4f5a6b"
FIXTURE_PHONE_NUMBER_ID = "66666666-7777-8888-9999-000000000000"

DROP_KEYS = {"secret", "credentials", "credentialIds", "headers", "token", "apiKey", "authorization", "monitor", "transport"}
PHONE = re.compile(r"(?<![\w+])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"\b(?:https?|wss?)://[^\s\"']+")


def _fictional(phone: str) -> bool:
    return re.sub(r"\D", "", phone)[-7:-2] == "55501"


def _name_pairs(names: dict[str, str]) -> list[tuple[re.Pattern, str]]:
    """Full names first, then their single words, so 'Hi Gurpreet' is replaced too."""
    pairs: dict[str, str] = {}
    for real, fake in names.items():
        pairs[real] = fake
        real_words, fake_words = real.split(), fake.split()
        if len(real_words) == len(fake_words) > 1:
            pairs.update({r: f for r, f in zip(real_words, fake_words) if len(r) > 2})
    return [(re.compile(rf"\b{re.escape(real)}\b", re.I), fake) for real, fake in sorted(pairs.items(), key=lambda p: -len(p[0]))]


def sanitize_payload(payload: dict, names: dict[str, str], call_id: str) -> dict:
    real_call_id = str(((payload.get("message") or {}).get("call") or {}).get("id") or "")
    name_pairs = _name_pairs(names)

    def clean_text(text: str) -> str:
        if real_call_id:
            text = text.replace(real_call_id, call_id)
        text = EMAIL.sub(FIXTURE_EMAIL, text)
        text = URL.sub(FIXTURE_URL, text)
        text = PHONE.sub(lambda m: m.group(0) if _fictional(m.group(0)) else FIXTURE_PHONE, text)
        for pattern, fake in name_pairs:
            text = pattern.sub(fake, text)
        return text

    def walk(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            if key == "metadata" and "attempt_id" in value:
                return {"attempt_id": 1}
            return {k: walk(v, k) for k, v in value.items() if k not in DROP_KEYS}
        if isinstance(value, list):
            return [walk(item, key) for item in value]
        if isinstance(value, str):
            if key == "orgId":
                return FIXTURE_ORG_ID
            if key == "phoneNumberId":
                return FIXTURE_PHONE_NUMBER_ID
            if key == "number":
                return FIXTURE_PHONE
            return clean_text(value)
        return value

    return walk(payload)


def personal_data_left(payload: Any, key: str = "") -> list[str]:
    """Anything that still looks like a real phone, email, URL or secret."""
    if isinstance(payload, dict):
        found = []
        for k, v in payload.items():
            if k in DROP_KEYS and v:
                found.append(f"{k} is set")
            found += personal_data_left(v, k)
        return found
    if isinstance(payload, list):
        return [item for value in payload for item in personal_data_left(value, key)]
    if not isinstance(payload, str):
        return []
    found = [f"phone in {key}" for m in PHONE.finditer(payload) if not _fictional(m.group(0))]
    found += [f"email in {key}" for m in EMAIL.finditer(payload) if m.group(0) != FIXTURE_EMAIL]
    found += [f"url in {key}" for m in URL.finditer(payload) if m.group(0) != FIXTURE_URL]
    return found
