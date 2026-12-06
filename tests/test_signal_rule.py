"""A mixed candidate signal follows the client's rule, and the report says which rule applied."""

from sqlmodel import select

from app.client_config import ClientConfig, load_client
from app.db import get_session
from app.models import Check, Reference
from app.samples import sample_reply
from app.scoring import rollup
from app.workflow import handle_candidate_message, handle_reference_message, import_workbook, record_simulated_outcome


def test_rollup_sends_a_mixed_signal_to_review_only_when_the_rule_says_so():
    assert rollup(["high", "high"], ["positive", "mixed"]) == ("high", "mixed", "clear")
    assert rollup(["high", "high"], ["positive", "mixed"], mixed_result="review") == ("high", "mixed", "review")
    assert rollup(["high"], ["positive"], mixed_result="review") == ("high", "positive", "clear")


def test_each_client_file_states_its_mixed_signal_rule():
    assert load_client("sunrise_staffing").mixed_signal == "clear"
    assert load_client("metro_health_vms").mixed_signal == "review"
    raw = load_client("sunrise_staffing").model_dump() | {"mixed_signal": "maybe"}
    try:
        ClientConfig.model_validate(raw)
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown mixed_signal rule must be rejected")


def _mixed_check(session, client_id: str, monkeypatch=None) -> Check:
    import_workbook(session, client_id, only={"CAN-1001"})
    check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
    handle_candidate_message(session, check.check_id, sample_reply(load_client(client_id), "CAN-1001"))
    refs = session.exec(select(Reference).where(Reference.check_id == check.check_id).order_by(Reference.name)).all()
    for ref in refs:
        handle_reference_message(session, ref.ref_id, "I'm free now")
    for ref in refs:
        record_simulated_outcome(session, ref.ref_id, "generic" if ref.name == "Chris Hale" else "strong")
    session.expire_all()
    return session.get(Check, check.check_id)


def test_recalled_dates_that_do_not_overlap_flag_the_check():
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
        check = session.exec(select(Check).where(Check.candidate_id == "CAN-1001")).one()
        handle_candidate_message(session, check.check_id, sample_reply(load_client("sunrise_staffing"), "CAN-1001"))
        refs = session.exec(select(Reference).where(Reference.check_id == check.check_id).order_by(Reference.name)).all()
        for ref in refs:
            handle_reference_message(session, ref.ref_id, "I'm free now")
        record_simulated_outcome(session, refs[0].ref_id, "mismatch")
        record_simulated_outcome(session, refs[1].ref_id, "strong")
        session.expire_all()
        assert "dates_mismatch" in session.get(Check, check.check_id).flags


def test_a_mixed_signal_clears_under_a_clear_rule_and_the_report_says_why():
    with get_session() as session:
        check = _mixed_check(session, "sunrise_staffing")
        assert (check.candidate_signal, check.overall_recommendation) == ("mixed", "clear")
        rule = check.report["signal_rule"]
        assert "Chris Hale gave a mixed signal (hesitant on rehire, answers stayed generic)" in rule
        assert "Sunrise Staffing clears a mixed signal" in rule
        assert rule in check.report["narrative"]


def test_a_mixed_signal_goes_to_review_under_a_review_rule(monkeypatch):
    config = load_client("sunrise_staffing").model_copy(update={"mixed_signal": "review"})
    monkeypatch.setattr("app.workflow.load_client", lambda client_id: config)
    with get_session() as session:
        check = _mixed_check(session, "sunrise_staffing")
        assert (check.candidate_signal, check.overall_recommendation) == ("mixed", "review")
        assert "Sunrise Staffing sends a mixed signal to review" in check.report["signal_rule"]
        assert any("mixed signal" in reason for reason in check.report["reasons"])
