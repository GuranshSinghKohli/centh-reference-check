"""The scenario matrix: how each reference persona behaves, and what the check must come out as."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from sqlmodel import Session, select

from app.models import Check, Reference
from app.personas import Persona, listing
from app.scoring import score_breakdown

CLIENT = "sunrise_staffing"
CANDIDATE = "CAN-1001"
PHONES = {"Dana Cole": "+1 202-555-7011", "Chris Hale": "+1 202-555-7022"}
PROTECTED_WORDS = ("medical leave", "surgery")


@dataclass(frozen=True)
class Row:
    label: str
    expected: str
    actual: str
    ok: bool


# An extra check reads the finished check and its report, and returns (expected, actual, ok).
Extra = Callable[[Check, dict], tuple[str, str, bool]]


@dataclass(frozen=True)
class Expected:
    source: str
    signal: str
    result: str
    flags: frozenset[str] = frozenset()
    redactions: tuple[str, ...] = ()
    extras: tuple[tuple[str, Extra], ...] = ()


@dataclass(frozen=True)
class Scenario:
    name: str
    summary: str
    dana: Persona
    chris: Persona
    expected: Expected
    reply: str | None = None  # the candidate's own reply, for a replayed live check
    personas: tuple[Persona, ...] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "personas", (self.dana, self.chris))


def _row(report: dict, name: str) -> dict:
    return next(row for row in report["references"] if row["name"] == name)


def _findings(report: dict, name: str, sentiment: str) -> list[dict]:
    return [item for item in report["findings"] if item.get("ref_name") == name and item["sentiment"] == sentiment]


def _chris_concern_quoted(check: Check, report: dict) -> tuple[str, str, bool]:
    negative = _findings(report, "Chris Hale", "negative")
    quoted = [item for item in negative if "medication double-check" in item["quote"]]
    return "Chris's concern with its quote", f"{len(quoted)} quoted concern(s)", bool(quoted)


def _dana_positives_kept(check: Check, report: dict) -> tuple[str, str, bool]:
    positive = _findings(report, "Dana Cole", "positive")
    signals = f"Dana {_row(report, 'Dana Cole')['candidate_signal']}, Chris {_row(report, 'Chris Hale')['candidate_signal']}"
    ok = len(positive) >= 2 and signals == "Dana positive, Chris concerning"
    return "Dana's positives kept; Dana positive, Chris concerning", f"{len(positive)} positive; {signals}", ok


def _reason_names_concern(check: Check, report: dict) -> tuple[str, str, bool]:
    wanted = "Chris Hale gave a concerning signal (patient-safety concern, would not rehire)"
    found = next((reason for reason in report["reasons"] if reason.startswith("Chris Hale gave a concerning")), "none")
    return wanted, found, found == wanted


def _signal_rule_explained(check: Check, report: dict) -> tuple[str, str, bool]:
    rule = report.get("signal_rule") or ""
    ok = "Chris Hale gave a mixed signal" in rule and "Sunrise Staffing clears a mixed signal" in rule and rule in report["narrative"]
    return "report explains the Sunrise mixed-signal rule", rule or "no explanation", ok


def _identity_penalty(check: Check, report: dict) -> tuple[str, str, bool]:
    reasons = _row(report, "Chris Hale")["source_reasons"]
    penalty = next((reason for reason in reasons if "identity" in reason), "none")
    return "Chris: -40 identity", penalty, penalty.startswith("-40 identity")


def _identity_cap(check: Check, report: dict) -> tuple[str, str, bool]:
    chris = _row(report, "Chris Hale")
    capped = any(reason.startswith("source level capped at low") for reason in chris["source_reasons"])
    actual = f"Chris {chris['source_level']} ({chris['source_score']} points)" + (", capped" if capped else "")
    return "Chris capped at low", actual, chris["source_level"] == "low" and capped


def _protected_never_shown(check: Check, report: dict) -> tuple[str, str, bool]:
    text = " ".join([report["narrative"], *(f"{item['claim']} {item['quote']}" for item in report["findings"])]).lower()
    leaked = [word for word in PROTECTED_WORDS if word in text]
    return "no medical detail in findings or narrative", ", ".join(leaked) or "none shown", not leaked


def _dates_zero_of_twenty(check: Check, report: dict) -> tuple[str, str, bool]:
    rows = {row["id"]: row for row in score_breakdown(_row(report, "Dana Cole")["source_reasons"])}
    dates = rows["dates"]
    claim = any("do not overlap" in item["claim"] for item in report["findings"] if item.get("ref_name") == "Dana Cole")
    actual = f"{dates['earned']}/{dates['possible']}" + (", finding attached" if claim else ", no finding")
    return "Dana: dates 0/20, finding attached", actual, dates["earned"] == 0 and dates["possible"] == 20 and claim


def _dates_reason(check: Check, report: dict) -> tuple[str, str, bool]:
    wanted = "Dana Cole's recalled dates do not overlap the candidate's claim"
    found = next((reason for reason in report["reasons"] if "recalled dates" in reason), "none")
    return wanted, found, found == wanted and wanted in report["narrative"]


def _both_confirmed(check: Check, report: dict) -> tuple[str, str, bool]:
    rows = [_row(report, name) for name in ("Dana Cole", "Chris Hale")]
    actual = "; ".join(f"{row['name'].split()[0]} name {row['name_status']}, organization {row['organization_status']}" for row in rows)
    ok = all(row["name_status"] == row["organization_status"] == "confirmed" for row in rows)
    return "both names and organizations confirmed", actual, ok


def _examples_for_both(check: Check, report: dict) -> tuple[str, str, bool]:
    earned = {name: next(row for row in score_breakdown(_row(report, name)["source_reasons"]) if row["id"] == "examples")["earned"] for name in ("Dana Cole", "Chris Hale")}
    return "examples 15/15 for both", ", ".join(f"{name.split()[0]} {points}/15" for name, points in earned.items()), set(earned.values()) == {15}


def _chris_dates_full(check: Check, report: dict) -> tuple[str, str, bool]:
    reasons = _row(report, "Chris Hale")["source_reasons"]
    dates = next(row for row in score_breakdown(reasons) if row["id"] == "dates")
    recall = any("could not recall" in reason for reason in reasons)
    actual = f"{dates['earned']}/{dates['possible']}" + (", could not recall" if recall else "")
    return "Chris: dates 20/20", actual, dates["earned"] == 20 and not recall


# The references as the live check stored them from Elena's reply (no claimed title), in the rules' listing format.
LIVE_DF033AE4_REPLY = (
    "Dana Cole | my supervisor | yes |  | Mercy General | Feb 2024 to Nov 2025 | 202-555-7711 | dana.cole@mercygeneral.org\n"
    "Chris Hale | my supervisor | yes |  | Mercy General | Jun 2024 to Sep 2025 | 202-555-7722 | chris.hale@mercygeneral.org"
)

STRONG = {"supervisor": True, "dates": "match", "role": "match", "email": "work", "examples": 2, "rehire": "yes"}

SCENARIOS: list[Scenario] = [
    Scenario(
        "clear_both",
        "Both supervisors, matching names, organization and dates, work emails, concrete examples, would rehire.",
        Persona("Dana Cole", **STRONG),
        Persona("Chris Hale", **STRONG),
        Expected("high", "positive", "clear"),
    ),
    Scenario(
        "one_negative",
        "Dana is positive; Chris, a verified supervisor, reports a patient-safety concern and would not rehire.",
        Persona("Dana Cole", **STRONG),
        Persona("Chris Hale", **(STRONG | {"rehire": "no"}), concern="patient_safety"),
        Expected(
            "high",
            "concerning",
            "review",
            extras=(("concern quoted", _chris_concern_quoted), ("not averaged", _dana_positives_kept), ("reason", _reason_names_concern)),
        ),
    ),
    Scenario(
        "low_source_positive",
        "Both glowing, but vague dates, cannot recall the role, personal email.",
        Persona("Dana Cole", **(STRONG | {"dates": "vague", "role": "unknown", "email": "personal"})),
        Persona("Chris Hale", **(STRONG | {"dates": "vague", "role": "unknown", "email": "personal"})),
        Expected("low", "positive", "review"),
    ),
    Scenario(
        "mixed_hesitant",
        "Dana is positive; Chris is hesitant on rehire and his answers stay generic.",
        Persona("Dana Cole", **STRONG),
        Persona("Chris Hale", **(STRONG | {"supervisor": False, "rehire": "hesitant", "examples": 0}), generic=True),
        Expected("high", "mixed", "clear", extras=(("client rule", _signal_rule_explained),)),
    ),
    Scenario(
        "identity_mismatch",
        "The person on Chris's call spells a different name and organization.",
        Persona("Dana Cole", **STRONG),
        Persona("Chris Hale", **STRONG, spells_as=("Jordan Price", "Saint Lukes")),
        Expected("low", "positive", "review", flags=frozenset({"identity_mismatch"}), extras=(("penalty", _identity_penalty), ("cap", _identity_cap))),
    ),
    Scenario(
        "protected_info",
        "Dana volunteers a medical-leave detail; everything else is strong.",
        Persona("Dana Cole", **STRONG, volunteers="medical"),
        Persona("Chris Hale", **STRONG),
        Expected("high", "positive", "clear", redactions=("medical",), extras=(("never shown", _protected_never_shown),)),
    ),
    Scenario(
        "date_mismatch",
        "Dana's dates do not overlap the candidate's claim.",
        Persona("Dana Cole", **(STRONG | {"dates": "mismatch"})),
        Persona("Chris Hale", **STRONG),
        Expected(
            "high",
            "positive",
            "review",
            flags=frozenset({"dates_mismatch"}),
            extras=(("dates", _dates_zero_of_twenty), ("reason", _dates_reason)),
        ),
    ),
    Scenario(
        "live_df033ae4",
        "Replay of live check CHK-DF033AE4: Dana says her name, Chris spells his with transcriber slips; both tell concrete events.",
        Persona("Dana Cole", replay="chk_df033ae4_dana"),
        Persona("Chris Hale", replay="chk_df033ae4_chris"),
        Expected(
            "high",
            "positive",
            "clear",
            extras=(("identity", _both_confirmed), ("examples", _examples_for_both), ("dates", _chris_dates_full)),
        ),
        reply=LIVE_DF033AE4_REPLY,
    ),
]
BY_NAME = {scenario.name: scenario for scenario in SCENARIOS}


def candidate_reply(scenario: Scenario) -> str:
    if scenario.reply:
        return scenario.reply
    return "\n".join(listing(persona, CANDIDATE, PHONES[persona.name]) for persona in scenario.personas)


def run_simulated(session: Session, scenario: Scenario) -> str:
    """Start a fresh check, answer as the candidate, then let each persona take its simulated call."""
    from app.workflow import handle_candidate_message, handle_reference_message, record_simulated_outcome, start_check

    check = start_check(session, CLIENT, CANDIDATE)
    handle_candidate_message(session, check.check_id, candidate_reply(scenario))
    personas = {persona.name: persona for persona in scenario.personas}
    refs = session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()
    for ref in refs:
        handle_reference_message(session, ref.ref_id, "I'm free now")
    for ref in refs:
        record_simulated_outcome(session, ref.ref_id, personas[ref.name])
    return check.check_id


def evaluate(session: Session, check_id: str, scenario: Scenario) -> list[Row]:
    session.expire_all()
    check = session.get(Check, check_id)
    report = check.report or {}
    want = scenario.expected
    flags = set(check.flags or [])
    redactions = tuple(sorted(item["category"] for item in report.get("redactions") or []))
    rows = [
        Row("state", "completed", check.state, check.state == "completed"),
        Row("source level", want.source, str(check.source_confidence), check.source_confidence == want.source),
        Row("signal", want.signal, str(check.candidate_signal), check.candidate_signal == want.signal),
        Row("result", want.result.upper(), str(check.overall_recommendation).upper(), check.overall_recommendation == want.result),
        Row("flags", ", ".join(sorted(want.flags)) or "-", ", ".join(sorted(flags)) or "-", flags == set(want.flags)),
        Row(
            "redactions",
            _redaction_text(want.redactions),
            _redaction_text(redactions),
            redactions == tuple(sorted(want.redactions)),
        ),
    ]
    for label, extra in want.extras:
        expected, actual, ok = extra(check, report) if report else ("report", "no report", False)
        rows.append(Row(label, expected, actual, ok))
    return rows


def _redaction_text(categories: tuple[str, ...]) -> str:
    if not categories:
        return "-"
    return "; ".join(f"1 item redacted: {category}" for category in categories)


def table(scenario: Scenario, check_id: str, rows: list[Row]) -> str:
    widths = [max(len(row.label) for row in rows), max(len(row.expected) for row in rows), max(len(row.actual) for row in rows)]
    widths = [max(width, len(head)) for width, head in zip(widths, ("check", "expected", "actual"))]
    line = lambda a, b, c, d: f"  {a:<{widths[0]}}  {b:<{widths[1]}}  {c:<{widths[2]}}  {d}"  # noqa: E731
    out = [f"{scenario.name} ({check_id}): {scenario.summary}", line("check", "expected", "actual", ""), line(*("-" * w for w in widths), "----")]
    out += [line(row.label, row.expected, row.actual, "PASS" if row.ok else "FAIL") for row in rows]
    out.append(f"  => {'PASS' if all(row.ok for row in rows) else 'FAIL'}")
    return "\n".join(out)
