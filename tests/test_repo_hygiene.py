"""Repository rules that are easy to break by accident: project docs present, secrets never in the example env."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(r"(KEY|TOKEN|SECRET|SID|PASSWORD)$")


def _example_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_project_md_summarises_the_prd():
    text = (ROOT / "PROJECT.md").read_text()
    for heading in ["## Stack", "## Workflow and states", "## Data model", "## Client configuration", "## Standout features", "## Data quirks", "## Conventions", "## Testing rules"]:
        assert heading in text
    assert "Next.js" in text
    assert "Real secrets go only in `.env`" in text
    assert "every claim restates a quoted finding" in text


def test_docs_hold_the_assignment_and_the_prd():
    assert (ROOT / "docs" / "Centh_AI_Reference_Check_Take-Home.pdf").stat().st_size > 0
    assert (ROOT / "docs" / "Centh_Reference_Check_PRD.pdf").stat().st_size > 0


def test_env_example_leaves_every_secret_empty():
    values = _example_env()
    secrets = {key: value for key, value in values.items() if SECRET.search(key)}
    assert {"OPENAI_API_KEY", "TWILIO_AUTH_TOKEN", "VAPI_API_KEY", "VAPI_WEBHOOK_SECRET"} <= secrets.keys()
    assert {key: value for key, value in secrets.items() if value} == {}
    for personal in ["TEST_PHONE", "TWILIO_FROM_NUMBER", "VAPI_PHONE_NUMBER_ID", "VAPI_PERSONA_PHONE_NUMBER_ID", "PUBLIC_BASE_URL"]:
        assert values[personal] == ""


def test_env_is_gitignored():
    result = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT)
    assert result.returncode == 0
