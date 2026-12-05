"""The reference-check workflow. Business rules come from ClientConfig; this file never checks
which client it is running for."""
import json
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import ats, channels
from .client_config import ClientConfig, get_client
from .db import connect, log_event, new_id, now_iso, row_to_dict
from .parsing import parse_references
from .states import TERMINAL, State, check_transition

TZ_WORDS = {
    "eastern": "America/New_York", "et": "America/New_York", "est": "America/New_York", "edt": "America/New_York",
    "central": "America/Chicago", "ct": "America/Chicago", "cst": "America/Chicago", "cdt": "America/Chicago",
    "mountain": "America/Denver", "mt": "America/Denver", "mst": "America/Denver", "mdt": "America/Denver",
    "pacific": "America/Los_Angeles", "pt": "America/Los_Angeles", "pst": "America/Los_Angeles",
    "pdt": "America/Los_Angeles",
}


class EligibilityError(Exception):
    pass


# ---------------------------------------------------------------- helpers

def _get(conn, table: str, key: str, value: str) -> dict | None:
    return row_to_dict(conn.execute(f"SELECT * FROM {table} WHERE {key} = ?", (value,)).fetchone())


def _refs(conn, check_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM refs WHERE check_id = ? ORDER BY rowid", (check_id,)).fetchall()
    return [row_to_dict(r) for r in rows]


def _add_flag(conn, check: dict, flag: str) -> None:
    flags = check.get("flags") or []
    if flag not in flags:
        flags.append(flag)
        conn.execute("UPDATE checks SET flags = ? WHERE check_id = ?", (json.dumps(flags), check["check_id"]))
        check["flags"] = flags


def _transition(conn, check: dict, new: State, reason: str | None = None) -> None:
    check_transition(check["state"], new)
    conn.execute("UPDATE checks SET state=?, state_reason=?, updated_at=? WHERE check_id=?",
                 (new.value, reason, now_iso(), check["check_id"]))
    log_event(conn, check["check_id"], "state_changed", {"from": check["state"], "to": new.value, "reason": reason})
    check["state"] = new.value
    check["state_reason"] = reason


def _pick_channel(preferences: list[str], email: str | None, phone: str | None) -> tuple[str, str] | None:
    for ch in preferences:
        if ch == "email" and email:
            return "email", email
        if ch == "sms" and phone:
            return "sms", phone
    return None


def _send(conn, check_id: str, party: str, channel: str, intended: str, body: str, subject: str) -> None:
    result = channels.send(channel, intended, body, subject=subject)
    conn.execute(
        """INSERT INTO messages (message_id, check_id, party, direction, channel, address, intended_address,
                                 body, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        (new_id("MSG"), check_id, party, "outbound", channel, result.get("address"), intended, body, now_iso()),
    )
    log_event(conn, check_id, "message_sent", {"party": party, "channel": channel, "provider": result.get("provider")})


def _record_inbound(conn, check_id: str, party: str, body: str, channel: str = "simulated") -> None:
    conn.execute(
        """INSERT INTO messages (message_id, check_id, party, direction, channel, address, intended_address,
                                 body, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        (new_id("MSG"), check_id, party, "inbound", channel, None, None, body, now_iso()),
    )


def _detect_time_zone(text: str) -> str | None:
    for token in re.findall(r"[A-Za-z]+", text.lower()):
        if token in TZ_WORDS:
            return TZ_WORDS[token]
    return None


# ---------------------------------------------------------------- step 0: start

def start_check(candidate_id: str, client_id: str) -> dict:
    client = get_client(client_id)
    with connect() as conn:
        cand = _get(conn, "candidates", "candidate_id", candidate_id)
        if not cand:
            raise EligibilityError(f"No candidate with id {candidate_id}")
        if cand["hiring_stage"] not in client.eligible_stages:
            raise EligibilityError(
                f"{candidate_id} is in stage '{cand['hiring_stage']}'. {client.name} only runs reference checks "
                f"for stages {client.eligible_stages}.")
        active = conn.execute(
            "SELECT check_id FROM checks WHERE candidate_id=? AND client_id=? AND state NOT IN (?,?,?)",
            (candidate_id, client_id, *[s.value for s in TERMINAL])).fetchone()
        if active:
            raise EligibilityError(f"{candidate_id} already has an active check {active['check_id']}")
        picked = _pick_channel(client.candidate_channels, cand["email"], cand["phone"])
        if not picked:
            raise EligibilityError(f"{candidate_id} has no contact method allowed by {client.name}")

        check = {"check_id": new_id("CHK"), "candidate_id": candidate_id, "client_id": client_id,
                 "state": State.AWAITING_REFERENCES.value, "flags": []}
        conn.execute(
            """INSERT INTO checks (check_id, candidate_id, client_id, state, flags, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?)""",
            (check["check_id"], candidate_id, client_id, check["state"], "[]", now_iso(), now_iso()))
        log_event(conn, check["check_id"], "check_started", {"client": client_id, "channel": picked[0]})

        for issue in cand["import_issues"]:
            if issue in ("missing_time_zone", "duplicate_name", "missing_email", "missing_phone"):
                _add_flag(conn, check, f"candidate_{issue}")

        body = _candidate_request_text(cand, client, ask_time_zone=not cand["time_zone"])
        _send(conn, check["check_id"], "candidate", picked[0], picked[1], body,
              subject=f"References needed for your {cand['role']} offer")
        ats.queue_event(conn, client, check, cand, "check_started", {"note": "Requested references from candidate"})
    ats.deliver_pending()
    return get_check(check["check_id"])


def _candidate_request_text(cand: dict, client: ClientConfig, ask_time_zone: bool) -> str:
    rules = []
    if client.require_supervisor:
        rules.append("at least one must have directly supervised you")
    if client.max_years_since_worked_together:
        rules.append(f"each should have worked with you in the last {client.max_years_since_worked_together} years")
    ask = f"{client.references_required} professional references"
    if rules:
        ask += f" ({'; '.join(rules)})"
    lines = [
        f"Hi {cand['first_name']}, congratulations on being selected for the {cand['role']} role with {client.name}!",
        "",
        f"To finish your reference check, please reply with {ask}.",
        "For each reference, include: full name, phone number, email, their job title / relationship to you, "
        "the organization, and the years you worked together.",
    ]
    if ask_time_zone:
        lines += ["", "Also, which time zone are you in? We want to schedule everything at a reasonable hour."]
    lines += ["", "Just reply to this message. Thank you!"]
    return "\n".join(lines)


# ---------------------------------------------------------------- step 1: collect references

def validate_references(refs: list[dict], client: ClientConfig, cand: dict) -> tuple[list[dict], list[str], list[str]]:
    """Returns (usable refs, problems to ask the candidate about, flags for the hiring team)."""
    this_year = datetime.now().year
    usable, problems, flags = [], [], []
    seen_contacts = set()
    needs_email = client.reference_channels == ["email"]
    cand_phone = re.sub(r"\D", "", cand["phone"] or "")[-10:]

    for ref in refs:
        label = ref.get("name") or "one of your references"
        missing = []
        if not ref.get("name"):
            missing.append("full name")
        if not ref.get("phone"):
            missing.append("phone number")  # every reference gets a call, so phone is always required
        if needs_email and not ref.get("email"):
            missing.append("email")
        if not ref.get("relationship"):
            missing.append("job title / relationship to you")
        if client.max_years_since_worked_together and not ref.get("worked_to"):
            missing.append("years you worked together")
        if missing:
            problems.append(f"For {label}: please add {', '.join(missing)}.")
            continue

        ref_phone = re.sub(r"\D", "", ref["phone"])[-10:]
        if cand_phone and ref_phone == cand_phone:
            flags.append(f"reference_phone_matches_candidate:{label}")
            problems.append(f"The phone number for {label} is the same as yours. Please give their own number.")
            continue
        if cand.get("email") and ref.get("email") == cand["email"]:
            flags.append(f"reference_email_matches_candidate:{label}")
            problems.append(f"The email for {label} is the same as yours. Please give their own email.")
            continue
        key = ref_phone or ref.get("email")
        if key in seen_contacts:
            problems.append(f"{label} has the same contact details as another reference. Please give a different person.")
            continue
        seen_contacts.add(key)

        limit = client.max_years_since_worked_together
        if limit and ref.get("worked_to") and this_year - ref["worked_to"] > limit:
            problems.append(f"{label} last worked with you in {ref['worked_to']}. {client.name} needs references "
                            f"from the last {limit} years.")
            continue
        usable.append(ref)

    shortfall = client.references_required - len(usable)
    if shortfall > 0 and not problems:
        problems.append(f"We need {client.references_required} references and have {len(usable)}. "
                        f"Please send {shortfall} more.")
    elif shortfall > 0:
        problems.append(f"In total we need {client.references_required} complete references.")
    if client.require_supervisor and not any(r.get("is_supervisor") for r in usable):
        problems.append("At least one reference needs to be someone who directly supervised you "
                        "(for example a manager or charge nurse).")
    return usable, problems, flags


def _merge_into_existing(conn, check_id: str, parsed: list[dict]) -> None:
    existing = _refs(conn, check_id)
    for p in parsed:
        target = None
        if p.get("name"):
            target = next((e for e in existing if e["name"] and e["name"].lower() == p["name"].lower()), None)
        if target is None and not p.get("name"):
            incomplete = [e for e in existing if not (e["phone"] and e["relationship"])]
            if len(incomplete) == 1:
                target = incomplete[0]
        if target:
            updates = {k: v for k, v in p.items() if v not in (None, False) and not target.get(k)}
            if p.get("is_supervisor"):
                updates["is_supervisor"] = 1
            if updates:
                sets = ", ".join(f"{k}=?" for k in updates)
                conn.execute(f"UPDATE refs SET {sets} WHERE ref_id=?", (*updates.values(), target["ref_id"]))
        else:
            conn.execute(
                """INSERT INTO refs (ref_id, check_id, name, phone, email, relationship, is_supervisor,
                                     organization, worked_from, worked_to) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (new_id("REF"), check_id, p["name"], p["phone"], p["email"], p["relationship"],
                 int(p["is_supervisor"]), p["organization"], p["worked_from"], p["worked_to"]))


def handle_candidate_reply(check_id: str, body: str, channel: str = "simulated") -> dict:
    with connect() as conn:
        check = _get(conn, "checks", "check_id", check_id)
        if not check:
            raise KeyError(check_id)
        if check["state"] != State.AWAITING_REFERENCES.value:
            _record_inbound(conn, check_id, "candidate", body, channel)
            log_event(conn, check_id, "inbound_ignored", {"reason": f"check is {check['state']}"})
            return get_check(check_id)

        client = get_client(check["client_id"])
        cand = _get(conn, "candidates", "candidate_id", check["candidate_id"])
        _record_inbound(conn, check_id, "candidate", body, channel)

        if not cand["time_zone"]:
            tz = _detect_time_zone(body)
            if tz:
                conn.execute("UPDATE candidates SET time_zone=? WHERE candidate_id=?", (tz, cand["candidate_id"]))
                cand["time_zone"] = tz
                log_event(conn, check_id, "time_zone_learned", {"time_zone": tz})

        parsed = parse_references(body)
        log_event(conn, check_id, "references_parsed", {"count": len(parsed)})
        _merge_into_existing(conn, check_id, parsed)

        usable, problems, flags = validate_references(_refs(conn, check_id), client, cand)
        for f in flags:
            _add_flag(conn, check, f)

        complete = len(usable) >= client.references_required and (
            not client.require_supervisor or any(r.get("is_supervisor") for r in usable))
        if complete:
            # Extra, unusable references don't block the check; they're just not contacted.
            usable_ids = {r["ref_id"] for r in usable}
            for r in _refs(conn, check_id):
                if r["ref_id"] not in usable_ids:
                    conn.execute("UPDATE refs SET status='not_used' WHERE ref_id=?", (r["ref_id"],))
            _transition(conn, check, State.CONTACTING_REFERENCES, f"{len(usable)} usable references")
            ats.queue_event(conn, client, check, cand, "references_collected",
                            {"note": f"{len(usable)} references received"})
            for ref in usable:
                _contact_reference(conn, check, client, cand, ref)
        else:
            attempts = (check["collect_attempts"] or 0) + 1
            conn.execute("UPDATE checks SET collect_attempts=? WHERE check_id=?", (attempts, check_id))
            if attempts >= client.max_collect_attempts:
                _transition(conn, check, State.NEEDS_REVIEW,
                            f"References still incomplete after {attempts} replies: " + " ".join(problems))
            else:
                picked = _pick_channel(client.candidate_channels, cand["email"], cand["phone"])
                msg = ("Thanks! We're almost there. A few things are missing:\n- " + "\n- ".join(problems)
                       + "\n\nJust reply with the missing details.")
                _send(conn, check_id, "candidate", picked[0], picked[1], msg, subject="A few reference details missing")
    ats.deliver_pending()
    return get_check(check_id)


# ---------------------------------------------------------------- step 2 (start): reach out to references

def propose_slots(client: ClientConfig, tz_name: str, now: datetime | None = None, count: int = 3) -> list[datetime]:
    """Next few call slots inside the client's call window, in the reference's local time."""
    tz = ZoneInfo(tz_name)
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    day = local.date() + timedelta(days=1)
    slots = []
    preferred_hours = [client.call_window.start_hour + 1, client.call_window.start_hour + 4,
                       client.call_window.end_hour - 2]
    while len(slots) < count:
        if not (client.call_window.weekdays_only and day.weekday() >= 5):
            hour = preferred_hours[len(slots) % len(preferred_hours)]
            slots.append(datetime(day.year, day.month, day.day, hour, 0, tzinfo=tz))
        day += timedelta(days=1)
    return slots


def _contact_reference(conn, check: dict, client: ClientConfig, cand: dict, ref: dict) -> None:
    picked = _pick_channel(client.reference_channels, ref.get("email"), ref.get("phone"))
    if not picked:
        _add_flag(conn, check, f"reference_unreachable:{ref['ref_id']}")
        conn.execute("UPDATE refs SET status='failed' WHERE ref_id=?", (ref["ref_id"],))
        return
    # Reference time zone is unknown at this point; use the candidate's as the best guess and ask to confirm.
    tz_name = ref.get("time_zone") or cand.get("time_zone") or "America/New_York"
    slots = propose_slots(client, tz_name)
    options = "\n".join(f"  {i + 1}) {s.strftime('%a %b %d, %I:%M %p %Z')}" for i, s in enumerate(slots))
    disclosure = (" The call is with an automated assistant and will be recorded so the hiring team gets an "
                  "accurate summary." if client.disclose_ai_and_recording else "")
    body = (
        f"Hi {ref['name'].split()[0]}, {cand['first_name']} {cand['last_name']} listed you as a professional reference "
        f"for a {cand['role']} role with {client.name}. Would you have about 10 minutes for a short phone call?"
        f"{disclosure}\n\nReply with 1, 2 or 3, or suggest another time:\n{options}\n\n"
        f"If you don't know {cand['first_name']} or would prefer not to give a reference, just reply STOP."
    )
    _send(conn, check["check_id"], ref["ref_id"], picked[0], picked[1], body,
          subject=f"Reference request for {cand['first_name']} {cand['last_name']}")
    conn.execute("UPDATE refs SET status='contacted', contact_attempts=contact_attempts+1, time_zone=? WHERE ref_id=?",
                 (tz_name, ref["ref_id"]))


# ---------------------------------------------------------------- cancel / candidate status changes

def cancel_check(check_id: str, reason: str) -> dict:
    with connect() as conn:
        check = _get(conn, "checks", "check_id", check_id)
        if not check:
            raise KeyError(check_id)
        if State(check["state"]) in TERMINAL:
            return get_check(check_id)
        _transition(conn, check, State.CANCELLED, reason)
        client = get_client(check["client_id"])
        cand = _get(conn, "candidates", "candidate_id", check["candidate_id"])
        ats.queue_event(conn, client, check, cand, "check_cancelled", {"note": reason})
    ats.deliver_pending()
    return get_check(check_id)


def update_candidate_stage(candidate_id: str, new_stage: str) -> list[str]:
    """Called when the ATS tells us a candidate's stage changed (e.g. withdrew mid-check)."""
    with connect() as conn:
        conn.execute("UPDATE candidates SET hiring_stage=? WHERE candidate_id=?", (new_stage, candidate_id))
        active = [r["check_id"] for r in conn.execute(
            "SELECT check_id FROM checks WHERE candidate_id=? AND state NOT IN (?,?,?)",
            (candidate_id, *[s.value for s in TERMINAL])).fetchall()]
    cancelled = []
    if new_stage in ("Withdrawn", "Rejected"):
        for cid in active:
            cancel_check(cid, f"Candidate stage changed to {new_stage}")
            cancelled.append(cid)
    return cancelled


# ---------------------------------------------------------------- read model

def get_check(check_id: str) -> dict:
    with connect() as conn:
        check = _get(conn, "checks", "check_id", check_id)
        if not check:
            raise KeyError(check_id)
        check["candidate"] = _get(conn, "candidates", "candidate_id", check["candidate_id"])
        check["references"] = _refs(conn, check_id)
        check["messages"] = [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM messages WHERE check_id=? ORDER BY created_at, rowid", (check_id,)).fetchall()]
        check["events"] = [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM events WHERE check_id=? ORDER BY event_id", (check_id,)).fetchall()]
        return check
