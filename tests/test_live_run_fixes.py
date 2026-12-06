"""Fixes from the first live run (check CHK-8E9909C9, Saturday evening)."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import llm
from app.client_config import load_client
from app.db import get_session
from app.main import app
from app.models import CallAttempt, Check, Event, Reference
from app.samples import sample_reply
from app.workflow import handle_candidate_message, handle_reference_message, handle_vapi_event, import_workbook, run_due, start_call

SATURDAY_EVENING = "2026-12-06T01:00:00+00:00"  # Saturday 8 PM in New York, outside every call window
THIRTY_SECONDS_LATER = "2026-12-06T01:00:30+00:00"


# ---- OpenAI strict structured outputs ----


def _strict_problems(schema: dict, path: str = "$") -> list[str]:
    problems = []
    if schema.get("type") == "object" or "properties" in schema:
        if schema.get("additionalProperties") is not False:
            problems.append(f"{path}: open-ended object")
        if sorted(schema.get("required", [])) != sorted(schema.get("properties", {})):
            problems.append(f"{path}: required does not list every property")
    for key, value in schema.items():
        if isinstance(value, dict):
            problems += _strict_problems(value, f"{path}.{key}")
        elif isinstance(value, list):
            problems += [p for i, item in enumerate(value) if isinstance(item, dict) for p in _strict_problems(item, f"{path}.{key}[{i}]")]
    return problems


@pytest.mark.parametrize("model", [llm.ExtractedReferenceList, llm.InterviewExtract, llm.NarrativeDraft, llm.RedactionList])
def test_every_llm_response_format_is_valid_for_openai_strict_mode(model):
    from openai.lib._pydantic import to_strict_json_schema

    assert _strict_problems(to_strict_json_schema(model)) == []


def test_interview_answers_still_accept_a_question_to_answer_mapping():
    extract = llm.InterviewExtract(answers={"rehire": "Yes"})
    assert extract.answer_map() == {"rehire": "Yes"}
    assert llm.InterviewExtract(answers=[{"question_id": "rehire", "answer": "Yes"}]).answer_map() == {"rehire": "Yes"}
