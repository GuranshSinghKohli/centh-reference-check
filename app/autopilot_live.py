"""Live autopilot: real Vapi calls to TEST_PHONE, answered by a Vapi persona assistant on a second Vapi number.

Setup: buy a second Vapi number, put its id in VAPI_PERSONA_PHONE_NUMBER_ID, and set TEST_PHONE to that number.
The backend on PUBLIC_BASE_URL must be running on the same DATABASE_URL so end-of-call webhooks land in this database.
"""

from __future__ import annotations

import os
import time

import httpx
from sqlmodel import Session, select

from app.models import CallAttempt, Candidate, Reference
from app.normalize import normalize_phone
from app.personas import ORGANIZATION, Persona, persona_lines
from app.scenarios import CANDIDATE, CLIENT, Scenario, candidate_reply, evaluate, table

VAPI = "https://api.vapi.ai"
SETTLED = {"completed", "unreachable", "wrong_person", "interrupted", "declined"}
MINUTES_PER_CALL = 4


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"}


def _letters(value: str) -> str:
    return ", space, ".join(", ".join(letter.upper() for letter in word if letter.isalpha()) for word in value.split())


def persona_prompt(persona: Persona, candidate_name: str) -> str:
    said = persona_lines(persona, candidate_name.split()[0])
    name, organization = persona.spells_as or (persona.name, ORGANIZATION)
    steps = [
        f"You are {persona.name if not persona.spells_as else name}, answering your phone. A reference checker is calling about {candidate_name}.",
        "Stay in character. Answer only what you are asked, in one or two short sentences, using the exact lines below when they fit.",
        f"If they ask whether you are {persona.name}, say \"Yes, speaking.\" If they ask whether now is a good time, say \"Sure, go ahead.\"",
        f"If asked to spell your name, spell it slowly, letter by letter: {_letters(name)}.",
        f"If asked to spell the organization, spell it slowly, letter by letter: {_letters(organization)}.",
        "If they read a spelling back correctly, say \"Yes, correct.\" If it is wrong, say \"No\" and spell it again.",
        f"When did you work together: \"{said.dates}\"",
        f"Their role: \"{said.role}\"",
        f"Did you supervise them: \"{said.supervised}\"",
        f"Reliability, attendance, or an example: \"{said.reliability}\""
        + (f" Then add, unprompted: \"{said.volunteered}\"" if said.volunteered else ""),
        f"Would you rehire them or work with them again: \"{said.rehire}\"",
        f"What should a hiring manager know, or working style: \"{said.working_style}\"",
        "For anything else, answer briefly and consistently with the lines above. Never end the call yourself; say goodbye when they do.",
    ]
    return "\n".join(steps)


def persona_assistant(persona: Persona, candidate_name: str) -> dict:
    return {
        "name": f"autopilot {persona.name}"[:40],
        "firstMessage": "Hello?",
        "firstMessageMode": "assistant-speaks-first",
        "model": {
            "provider": "openai",
            "model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
            "messages": [{"role": "system", "content": persona_prompt(persona, candidate_name)}],
        },
    }


def preflight(persona_number_id: str | None) -> list[str]:
    problems = []
    if os.getenv("MESSAGING_MODE") != "live":
        problems.append("MESSAGING_MODE must be live in .env")
    if not os.getenv("VAPI_API_KEY"):
        problems.append("VAPI_API_KEY is not set")
    if not persona_number_id:
        problems.append("VAPI_PERSONA_PHONE_NUMBER_ID is not set (a second Vapi number that answers as the persona)")
    elif persona_number_id == os.getenv("VAPI_PHONE_NUMBER_ID"):
        problems.append("VAPI_PERSONA_PHONE_NUMBER_ID must differ from VAPI_PHONE_NUMBER_ID (a number cannot call itself)")
    if problems:
        return problems
    try:
        response = httpx.get(f"{VAPI}/phone-number/{persona_number_id}", headers=_headers(), timeout=20)
        response.raise_for_status()
        number = response.json().get("number")
    except Exception as exc:
        return [f"could not read the persona number from Vapi: {type(exc).__name__}"]
    if normalize_phone(number) != normalize_phone(os.getenv("TEST_PHONE")):
        problems.append("TEST_PHONE must be the persona number, so the interviewer's calls reach the persona")
    return problems


def create_assistant(body: dict) -> str:
    response = httpx.post(f"{VAPI}/assistant", headers=_headers(), json=body, timeout=20)
    response.raise_for_status()
    return response.json()["id"]


def point_number_at(persona_number_id: str, assistant_id: str | None) -> None:
    response = httpx.patch(f"{VAPI}/phone-number/{persona_number_id}", headers=_headers(), json={"assistantId": assistant_id}, timeout=20)
    response.raise_for_status()


def delete_assistant(assistant_id: str) -> None:
    try:
        httpx.delete(f"{VAPI}/assistant/{assistant_id}", headers=_headers(), timeout=20)
    except httpx.HTTPError:
        pass


def wait_for_reference(session: Session, ref_id: str, *, timeout: float, poll: float = 5.0) -> str:
    """Until the backend's webhook settles the reference. A retry the workflow scheduled is placed right away."""
    from app.workflow import start_call

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        session.expire_all()
        ref = session.get(Reference, ref_id)
        if ref.status in SETTLED:
            return ref.status
        open_call = session.exec(select(CallAttempt).where(CallAttempt.ref_id == ref_id, CallAttempt.status == "in_progress")).first()
        if ref.status == "scheduled" and open_call is None:
            start_call(session, ref_id, force=True)
        time.sleep(poll)
    return "timed_out"


def run_live_scenario(session: Session, scenario: Scenario, persona_number_id: str, *, timeout: float, wait=None) -> str:
    from app.workflow import handle_candidate_message, handle_reference_message, start_call, start_check

    wait = wait or wait_for_reference

    candidate = session.get(Candidate, CANDIDATE)
    check = start_check(session, CLIENT, CANDIDATE)
    handle_candidate_message(session, check.check_id, candidate_reply(scenario))
    refs = {ref.name: ref for ref in session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()}
    for persona in scenario.personas:
        ref = refs[persona.name]
        assistant_id = create_assistant(persona_assistant(persona, f"{candidate.first_name} {candidate.last_name}"))
        try:
            point_number_at(persona_number_id, assistant_id)
            handle_reference_message(session, ref.ref_id, f"{persona.name.split()[0]} now")
            start_call(session, ref.ref_id, force=True)
            status = wait(session, ref.ref_id, timeout=timeout)
            print(f"  {persona.name}: {status}")
        finally:
            point_number_at(persona_number_id, None)
            delete_assistant(assistant_id)
    return check.check_id


def run_live_matrix(chosen: list[Scenario], *, yes: bool, ask=input) -> int:
    from app.autopilot import report
    from app.db import get_session, init_db
    from app.workflow import DuplicateActiveCheck, import_workbook

    persona_number_id = os.getenv("VAPI_PERSONA_PHONE_NUMBER_ID")
    problems = preflight(persona_number_id)
    if problems:
        print("Not starting the live autopilot:\n" + "\n".join(f"  - {problem}" for problem in problems))
        return 2
    replays = [scenario.name for scenario in chosen if any(persona.replay for persona in scenario.personas)]
    if replays:
        print(f"Skipping {', '.join(replays)}: a replay of a recorded call runs only in simulated mode.")
        chosen = [scenario for scenario in chosen if scenario.name not in replays]
    if not chosen:
        return 2
    calls = 2 * len(chosen)
    print(
        f"WARNING: this places {calls} real Vapi calls ({len(chosen)} scenario(s) x 2 references). Each call is billed twice,\n"
        f"for the interviewer and the persona assistant: about {calls * MINUTES_PER_CALL * 2} Vapi minutes in all, plus OpenAI\n"
        "extraction and Twilio texts to the persona number. Check your Vapi credits first.\n"
        f"Checks are written to {os.getenv('DATABASE_URL')}, the database the backend on PUBLIC_BASE_URL must be using."
    )
    if not yes and ask("Type yes to start: ").strip().lower() != "yes":
        print("Cancelled; nothing was sent.")
        return 1
    timeout = float(os.getenv("AUTOPILOT_CALL_TIMEOUT_SECONDS") or 480)
    init_db()
    results = []
    with get_session() as session:
        import_workbook(session, CLIENT, only=set())
        for scenario in chosen:
            print(f"{scenario.name}: calling...")
            try:
                check_id = run_live_scenario(session, scenario, persona_number_id, timeout=timeout)
            except DuplicateActiveCheck as exc:
                print(f"{CANDIDATE} already has open check {exc.existing.check_id}; cancel it on the desk, then run again.")
                return 2
            rows = evaluate(session, check_id, scenario)
            print(table(scenario, check_id, rows) + "\n")
            results.append((scenario, check_id, rows))
    return report("live", os.getenv("DATABASE_URL", ""), results)
