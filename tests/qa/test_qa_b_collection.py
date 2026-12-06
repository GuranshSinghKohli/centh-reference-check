"""B. Candidate collection: how the candidate's reply becomes references, and what we ask for when it falls short."""

import pytest
from sqlmodel import select

from app.db import get_session
from app.llm import ExtractedReference, ExtractedReferenceList
from app.models import Check, Reference
from app.workflow import handle_candidate_message

from .harness import last_text, start


def line(name, relationship, supervisor, organization, dates, phone, title="Registered Nurse"):
    return f"{name} | {relationship} | {supervisor} | {title} | {organization} | {dates} | {phone} | "


DANA = line("Dana Cole", "former supervisor", "yes", "Mercy General", "2024-02 to 2025-11", "+1 202-555-7001")
CHRIS = line("Chris Hale", "colleague", "no", "Mercy General", "2024-06 to 2025-09", "+1 202-555-7101")
PRIYA = line("Priya Raman", "colleague", "no", "Mercy General", "2024-01 to 2025-10", "+1 202-555-7201")
JO = line("Jo Banks", "colleague", "no", "Mercy General", "2024-03 to 2025-08", "+1 202-555-7301")
OLD = line("Sam Old", "colleague", "no", "Mercy General", "2019-01 to 2021-06", "+1 202-555-7401")
NO_PHONE = line("Chris Hale", "colleague", "no", "Mercy General", "2024-06 to 2025-09", "")
SELF = line("Elena Park", "colleague", "no", "Mercy General", "2024-01 to 2025-10", "+1 202-555-0100")


def _state(session, check_id):
    session.expire_all()
    check = session.get(Check, check_id)
    refs = session.exec(select(Reference).where(Reference.check_id == check_id)).all()
    return check, refs


def _summary(check, refs):
    contacted = sorted(ref.name for ref in refs if ref.status == "contacted")
    return f"state {check.state}; contacted {contacted}; attempts {check.collect_attempts}"


# (case id, client, candidate's messages, expected state, expected contacted names, the last ask must contain, must not contain)
CASES = [
    ("full references in one message", "sunrise_staffing", [f"{DANA}\n{CHRIS}"], "contacting_references", ["Chris Hale", "Dana Cole"], [], []),
    ("split across two messages", "sunrise_staffing", [DANA, CHRIS], "contacting_references", ["Chris Hale", "Dana Cole"], [], []),
    ("numbered list", "sunrise_staffing", [f"1) {DANA}\n2. {CHRIS}"], "contacting_references", ["Chris Hale", "Dana Cole"], [], []),
    (
        "missing phone asks only for the phone",
        "sunrise_staffing",
        [f"{DANA}\n{NO_PHONE}"],
        "awaiting_references",
        [],
        ["For Chris Hale, please add their phone number"],
        ["didn't fit", "So far we have"],
    ),
    ("missing phone, then supplied", "sunrise_staffing", [f"{DANA}\n{NO_PHONE}", CHRIS], "contacting_references", ["Chris Hale", "Dana Cole"], [], []),
    (
        "duplicate reference (same phone twice)",
        "sunrise_staffing",
        [f"{DANA}\n{DANA.replace('Dana Cole', 'Dana C.')}"],
        "awaiting_references",
        [],
        ["So far we have 1 of the 2"],
        [],
    ),
    ('"The references" counts an attempt and re-asks', "sunrise_staffing", ["The references"], "awaiting_references", [], ["So far we have 0 of the 2"], []),
    ('"now" counts an attempt and re-asks', "sunrise_staffing", ["now"], "awaiting_references", [], ["So far we have 0 of the 2"], []),
    ("max attempts goes to needs_review", "sunrise_staffing", ["now", "now", "now"], "needs_review", [], [], []),
    (
        "Metro: fewer than 3 references",
        "metro_health_vms",
        [f"{DANA}\n{CHRIS}"],
        "awaiting_references",
        [],
        ["So far we have 2 of the 3"],
        ["supervised", "didn't fit"],
    ),
    (
        "Metro: no supervisor",
        "metro_health_vms",
        [f"{CHRIS}\n{PRIYA}\n{JO}"],
        "awaiting_references",
        [],
        ["At least one should be someone who supervised you"],
        ["So far we have"],
    ),
    (
        "Metro: a reference outside the last 2 years",
        "metro_health_vms",
        [f"{DANA}\n{CHRIS}\n{OLD}"],
        "awaiting_references",
        [],
        ["So far we have 2 of the 3", "Sam Old", "last 2 years"],
        ["supervised", "didn't fit"],
    ),
    ("Metro: all rules met", "metro_health_vms", [f"{DANA}\n{CHRIS}\n{PRIYA}"], "contacting_references", ["Chris Hale", "Dana Cole", "Priya Raman"], [], []),
]


@pytest.mark.parametrize("client,bodies,state,names,must,must_not", [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_candidate_reply(qa, client, bodies, state, names, must, must_not):
    with get_session() as session:
        check = start(session, client)
        before = check.collect_attempts
        for body in bodies:
            handle_candidate_message(session, check.check_id, body)
        check, refs = _state(session, check.check_id)
        ask = last_text(session, check.check_id, "candidate")
        qa(
            input=" / ".join(body.replace("\n", " ⏎ ") for body in bodies) + f" ({client})",
            expected=f"state {state}; contacted {names}; ask has {must}, not {must_not}",
            actual=f"{_summary(check, refs)}; ask: {ask}",
        )
        assert check.state == state
        assert sorted(ref.name for ref in refs if ref.status == "contacted") == names
        for phrase in must:
            assert phrase in ask
        for phrase in must_not:
            assert phrase not in ask
        if state == "awaiting_references" and not names:
            assert check.collect_attempts == before + len(bodies)


def test_free_text_references_are_read_by_the_model_and_grounded(qa, monkeypatch):
    body = "Dana Cole was my supervisor at Mercy General, 202-555-7001. Chris Hale, a colleague there, 202-555-7101."
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        "app.llm.extract_references_llm",
        lambda text: ExtractedReferenceList(
            references=[
                ExtractedReference(name="Dana Cole", relationship="supervisor", is_supervisor=True, organization="Mercy General", phone="202-555-7001"),
                ExtractedReference(name="Chris Hale", relationship="colleague", organization="Mercy General", phone="202-555-7101"),
            ]
        ),
    )
    with get_session() as session:
        check = start(session)
        handle_candidate_message(session, check.check_id, body)
        check, refs = _state(session, check.check_id)
        qa(input=body, expected="state contacting_references; contacted ['Chris Hale', 'Dana Cole']", actual=_summary(check, refs))
        assert check.state == "contacting_references"
        assert sorted(ref.name for ref in refs if ref.status == "contacted") == ["Chris Hale", "Dana Cole"]


def test_candidate_listing_herself_is_flagged(qa):
    with get_session() as session:
        check = start(session)
        handle_candidate_message(session, check.check_id, f"{DANA}\n{SELF}")
        check, refs = _state(session, check.check_id)
        qa(
            input="Dana Cole + Elena Park with the candidate's own phone",
            expected="self_contact flag on the check (scored -40 if the call happens)",
            actual=f"flags {check.flags}; {_summary(check, refs)}",
        )
        assert "self_contact" in (check.flags or [])
