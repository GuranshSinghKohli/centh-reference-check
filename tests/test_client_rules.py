"""Client rules for a date mismatch, and the identity-mismatch cap on a reference's source level."""

from sqlmodel import select

from app.client_config import ClientConfig, load_client
from app.db import get_session
from app.models import Check, Reference
from app.samples import sample_reply
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook, record_simulated_outcome

DATES_REASON = "Dana Cole's recalled dates do not overlap the candidate's claim"


def _check(session, outcomes: dict[str, str]) -> Check:
    import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
    check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
    handle_candidate_message(session, check.check_id, sample_reply(load_client("sunrise_staffing"), "CAN-1001"))
    refs = session.exec(select(Reference).where(Reference.check_id == check.check_id)).all()
    for ref in refs:
        handle_reference_message(session, ref.ref_id, "I'm free now")
    for ref in refs:
        record_simulated_outcome(session, ref.ref_id, outcomes.get(ref.name, "strong"))
    session.expire_all()
    return session.get(Check, check.check_id)


def _with(monkeypatch, **changes) -> None:
    config = load_client("sunrise_staffing").model_copy(update=changes)
    monkeypatch.setattr("app.workflow.load_client", lambda client_id: config)


def _dana_dates_mismatch(monkeypatch):
    """Dana remembers 2016-2018 but is otherwise strong, so only the date rule decides the result."""
    from app.personas import Persona

    dana = Persona("Dana Cole", dates="mismatch")
    real = __import__("app.voice.simulate", fromlist=["build"]).build
    monkeypatch.setattr("app.workflow.build_simulation", lambda scenario, candidate, ref: real(dana if ref.name == "Dana Cole" else scenario, candidate, ref))


def test_each_client_defaults_to_review_on_a_date_mismatch():
    assert load_client("sunrise_staffing").date_mismatch == "review"
    assert load_client("metro_health_vms").date_mismatch == "review"
    raw = load_client("sunrise_staffing").model_dump() | {"date_mismatch": "ignore"}
    try:
        ClientConfig.model_validate(raw)
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown date_mismatch rule must be rejected")


def test_review_rule_sends_a_date_mismatch_to_review_and_says_why(monkeypatch):
    _dana_dates_mismatch(monkeypatch)
    with get_session() as session:
        check = _check(session, {})
        assert "dates_mismatch" in check.flags
        assert (check.source_confidence, check.overall_recommendation) == ("high", "review")
        assert DATES_REASON in check.report["reasons"]
        assert DATES_REASON in check.report["narrative"]


def test_flag_rule_keeps_the_flag_but_lets_the_scores_decide(monkeypatch):
    _dana_dates_mismatch(monkeypatch)
    _with(monkeypatch, date_mismatch="flag")
    with get_session() as session:
        check = _check(session, {})
        assert "dates_mismatch" in check.flags
        assert check.overall_recommendation == "clear"
        assert DATES_REASON not in check.report["reasons"]
