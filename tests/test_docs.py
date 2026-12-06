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
    "Say first, spell only on a mismatch, plus transcriber hints",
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
    "A real reference flagged as someone else, with no examples or dates",
    "Good calls, wrong scores",
]
SECRET_SHAPES = [r"\bsk-[A-Za-z0-9]{10,}", r"\bAC[0-9a-f]{32}\b", r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"]


def _section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else None]


@pytest.mark.parametrize(
    "heading",
    ["Architecture", "Quick start", "Non-obvious decisions", "Data quirks", "Onboarding a new client", "Known gaps", "Lessons from live testing", "Scenario matrix", "Testing"],
)
def test_readme_has_each_section(heading):
    assert f"## {heading}" in README


def test_readme_scenario_matrix_matches_the_expectations_in_code():
    from app.scenarios import SCENARIOS

    section = _section(README, "Scenario matrix")
    rows = {cells[0].strip("` "): cells for cells in (line.strip("|").split("|") for line in section.splitlines() if line.startswith("| `"))}
    assert list(rows) == [scenario.name for scenario in SCENARIOS]
    for scenario in SCENARIOS:
        want = scenario.expected
        assert rows[scenario.name][3].strip() == f"{want.source} / {want.signal} / {want.result.upper()}", scenario.name
    assert "python scripts/autopilot.py --all" in section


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


@pytest.mark.parametrize("name", ["README.md", "DEMO.md"])
def test_docs_name_env_vars_but_carry_no_secret_values(name):
    text = (ROOT / name).read_text()
    for shape in SECRET_SHAPES:
        assert not re.search(shape, text), shape
    assert not re.search(r"(API_KEY|AUTH_TOKEN|WEBHOOK_SECRET)=\S", text)


DEMO = (ROOT / "DEMO.md").read_text() if (ROOT / "DEMO.md").exists() else ""


@pytest.mark.parametrize(
    "item",
    ["ngrok", "doctor", "Vapi has credits", "Clear inbox", "Close the `.env` tab", "Do Not Disturb", "reset_live_demo.py --yes"],
)
def test_demo_checklist_covers_each_item(item):
    assert item in _section(DEMO, "Pre-demo checklist")


def test_demo_script_segments_run_in_order_within_fifteen_minutes():
    starts = re.findall(r"^### (\d+):(\d\d)–(\d+):(\d\d) · (.+)$", DEMO, re.M)
    names = [name for *_, name in starts]
    assert names == [
        "Intro and architecture",
        "Data quirks (Candidates page)",
        "Live run",
        "Failure case: an interrupted call that resumes",
        "Second client",
        "Non-obvious decisions",
        "Lessons from live testing",
        "Known gaps",
    ]
    end = int(starts[-1][2]) * 60 + int(starts[-1][3])
    assert 12 * 60 <= end <= 15 * 60


def test_demo_reference_reply_uses_fresh_numbers_and_emails_and_lists_dana_last():
    reply = [line.strip() for line in DEMO[DEMO.index("Reply with exactly this") :].split("```")[1].strip().splitlines()]
    phones = [line.split(" | ")[6] for line in reply]
    emails = [line.split(" | ")[7] for line in reply]
    assert len(set(phones)) == 2 and len(set(emails)) == 2
    assert not any(phone.endswith(("7001", "7101")) for phone in phones)
    assert reply[-1].startswith("Dana Cole")


def test_demo_fallback_never_writes_the_live_inbox():
    fallback = _section(DEMO, "Fallback plan")
    assert "MOCK_ATS_STORE=data/ats_updates.demo.json" in fallback and "--port 8011" in fallback
    assert "python scripts/demo.py" in fallback and "MESSAGING_MODE=simulated" in fallback
