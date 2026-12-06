"""The README and demo script keep the sections the demo relies on, and never carry secret values."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()

DECISIONS = [
    "Two-axis confidence",
    "Blind corroboration",
    "Evidence-linked findings",
    "Protected-information guardrail",
    "Deterministic name spelling plus transcriber hints",
    "Identity mismatch",
    "Reference-ring detection",
    "LLM extracts, code decides",
    "Per-client YAML",
    "ATS outbox",
    "Test-phone redirect and simulated mode",
    "Operator override versus the call window",
    "Interrupted-call resume",
    "Turn-taking tuning",
]
LESSONS = [
    "OpenAI strict-schema bug",
    "Turn-taking: cut-offs, then over-long waits",
    "Speech-to-text mangling names",
    "Voicemail false positives",
    "Silence timeouts misread as no answer",
    "Calling without naming the person",
    "Reference reuse caught by ring detection",
    "Demo and test data leaking into the real ATS",
]
SECRET_SHAPES = [r"\bsk-[A-Za-z0-9]{10,}", r"\bAC[0-9a-f]{32}\b", r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"]


def _section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else None]


@pytest.mark.parametrize(
    "heading",
    ["Architecture", "Quick start", "Non-obvious decisions", "Data quirks", "Onboarding a new client", "Known gaps", "Lessons from live testing", "Testing"],
)
def test_readme_has_each_section(heading):
    assert f"## {heading}" in README


def test_readme_architecture_is_a_mermaid_diagram():
    assert "```mermaid" in _section(README, "Architecture")


@pytest.mark.parametrize("topic", DECISIONS)
def test_readme_explains_each_decision_as_problem_action_reason(topic):
    section = _section(README, "Non-obvious decisions")
    block = section[section.index(f"**{topic}.**") :].split("\n\n")[0]
    assert "Problem:" in block and "What I did:" in block and "Why:" in block


@pytest.mark.parametrize("lesson", LESSONS)
def test_readme_lists_each_live_testing_lesson_with_its_fix(lesson):
    section = _section(README, "Lessons from live testing")
    line = next(line for line in section.splitlines() if line.startswith(f"- **{lesson}.**"))
    assert "Fix:" in line


@pytest.mark.parametrize("name", ["README.md"])
def test_docs_name_env_vars_but_carry_no_secret_values(name):
    text = (ROOT / name).read_text()
    for shape in SECRET_SHAPES:
        assert not re.search(shape, text), shape
    assert not re.search(r"(API_KEY|AUTH_TOKEN|WEBHOOK_SECRET)=\S", text)
