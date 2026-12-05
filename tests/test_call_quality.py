import re

import pytest
from sqlmodel import select

from app.client_config import load_client
from app.db import get_session
from app.models import CallAttempt, Check, Reference
from app.samples import sample_reply
from app.voice.prompt import build_assistant_prompt, first_message
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook


def _scheduled_ref(session, candidate_id="CAN-1001"):
    import_workbook(session, "sunrise_staffing", only={candidate_id})
    check = session.exec(select(Check).where(Check.candidate_id == candidate_id)).one()
    handle_candidate_message(session, check.check_id, sample_reply(load_client("sunrise_staffing"), candidate_id))
    for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all():
        handle_reference_message(session, ref.ref_id, "I'm free now")
    return session.exec(select(Reference).where(Reference.check_id == check.check_id, Reference.name == "Dana Cole")).one()


# ---- 1. Name accuracy ----


def test_prompt_asks_to_spell_names_once_and_read_them_back():
    prompt = build_assistant_prompt(load_client("sunrise_staffing"), candidate_name="Elena Park", reference_name="Dana Cole")
    lowered = prompt.lower()
    assert "spell" in lowered
    assert "person's name or an organization's name" in lowered
    assert re.search(r"so that's [A-Z](?:-[A-Z])+, correct\?", prompt, re.I)
    assert "only once per name" in lowered
    assert "unconfirmed" in lowered


def test_interview_extraction_asks_for_name_spellings(monkeypatch):
    from app import llm

    seen = {}

    def fake_parse(system, user, response_format):
        seen["system"] = system
        return response_format()

    monkeypatch.setattr(llm, "_parse", fake_parse)
    result = llm.extract_interview_llm([{"t_seconds": 1.0, "speaker": "reference", "text": "Hi"}], ["rehire"])
    assert result.name_spellings == []
    assert "name_spellings" in seen["system"]
    assert "confirmed" in seen["system"]


def test_unconfirmed_name_spellings_are_stored_with_the_call(monkeypatch):
    from app.llm import NameSpelling
    from app.voice import simulate
    from app.workflow import record_simulated_outcome

    original = simulate.build

    def with_spellings(scenario, candidate, ref):
        extract, transcript = original(scenario, candidate, ref)
        extract.name_spellings = [
            NameSpelling(name="Dana Cole", kind="person", spelled="D-A-N-A C-O-L-E", confirmed=True),
            NameSpelling(name="Mercy General", kind="organization", spelled=None, confirmed=False),
        ]
        return extract, transcript

    monkeypatch.setattr("app.workflow.build_simulation", with_spellings)
    with get_session() as session:
        ref = _scheduled_ref(session)
        record_simulated_outcome(session, ref.ref_id, "strong")
        attempt = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref.ref_id)).one()
        spellings = attempt.structured_answers["name_spellings"]
        assert spellings[0] == {"name": "Dana Cole", "kind": "person", "spelled": "D-A-N-A C-O-L-E", "confirmed": True}
        assert spellings[1]["confirmed"] is False
        assert attempt.structured_answers["unconfirmed_names"] == ["Mercy General"]
