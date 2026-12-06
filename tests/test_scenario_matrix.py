"""Every scenario in the matrix, run in simulated mode on every test run."""

import pytest

from app.db import get_session
from app.scenarios import BY_NAME, SCENARIOS, evaluate, run_simulated, table
from app.workflow import _attach_finding, import_workbook

NAMES = ["clear_both", "one_negative", "low_source_positive", "mixed_hesitant", "identity_mismatch", "protected_info", "date_mismatch", "live_df033ae4"]


def test_the_matrix_holds_the_eight_scenarios_in_order():
    assert [scenario.name for scenario in SCENARIOS] == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_scenario_lands_in_its_expected_state(name):
    scenario = BY_NAME[name]
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
        check_id = run_simulated(session, scenario)
        rows = evaluate(session, check_id, scenario)
    assert all(row.ok for row in rows), table(scenario, check_id, rows)


def test_a_failing_expectation_shows_up_as_fail_in_the_table():
    from dataclasses import replace

    scenario = replace(BY_NAME["clear_both"], expected=replace(BY_NAME["clear_both"].expected, result="review"))
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
        check_id = run_simulated(session, scenario)
        rows = evaluate(session, check_id, scenario)
    printed = table(scenario, check_id, rows)
    assert "result" in printed and "REVIEW" in printed and "CLEAR" in printed
    assert printed.rstrip().endswith("=> FAIL")


def test_a_date_mismatch_finding_quotes_the_spoken_month_not_the_iso_date():
    findings = []
    transcript = [{"t_seconds": 8.0, "speaker": "reference", "text": "We worked together from January 2016 until June 2018."}]
    _attach_finding(findings, transcript, "2016-01", "Recalled dates do not overlap.")
    assert findings and findings[0]["quote"].startswith("We worked together from January 2016")
