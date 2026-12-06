"""Run scenarios from the matrix end to end and compare each check with what the scenario expects."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from app.scenarios import BY_NAME, SCENARIOS, Row, Scenario, evaluate, run_simulated, table

ROOT = Path(__file__).resolve().parent.parent


def runs_file() -> Path:
    return Path(os.getenv("AUTOPILOT_RUNS") or ROOT / "data" / "autopilot_runs.json")


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scripts/autopilot.py", description=__doc__)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--scenario", choices=list(BY_NAME), help="run one scenario")
    which.add_argument("--all", action="store_true", help="run the whole matrix")
    which.add_argument("--list", action="store_true", help="list the scenarios")
    parser.add_argument("--live", action="store_true", help="real Vapi calls answered by the Vapi persona (uses credits)")
    parser.add_argument("--yes", action="store_true", help="with --live: skip the credit-usage confirmation")
    return parser.parse_args(argv)


def save_runs(mode: str, database: str, results: list[tuple[Scenario, str, list[Row]]]) -> Path:
    path = runs_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "mode": mode,
                "database": database,
                "runs": [
                    {"scenario": scenario.name, "check_id": check_id, "passed": all(row.ok for row in rows)}
                    for scenario, check_id, rows in results
                ],
            },
            indent=2,
        )
        + "\n"
    )
    return path


def report(mode: str, database: str, results: list[tuple[Scenario, str, list[Row]]]) -> int:
    passed = sum(all(row.ok for row in rows) for _, _, rows in results)
    path = save_runs(mode, database, results)
    print(f"\n{passed}/{len(results)} scenarios passed ({mode}). Check IDs saved to {path}")
    for scenario, check_id, rows in results:
        print(f"  {'PASS' if all(row.ok for row in rows) else 'FAIL'}  {scenario.name:<20} {check_id}  http://localhost:3000/checks/{check_id}")
    return 0 if passed == len(results) else 1


def run_simulated_matrix(chosen: list[Scenario]) -> int:
    from app.db import get_session, init_db
    from app.workflow import import_workbook

    init_db()
    results = []
    with get_session() as session:
        import_workbook(session, "sunrise_staffing", only=set())
        for scenario in chosen:
            check_id = run_simulated(session, scenario)
            rows = evaluate(session, check_id, scenario)
            print(table(scenario, check_id, rows) + "\n")
            results.append((scenario, check_id, rows))
    database = os.getenv("DATABASE_URL", "")
    code = report("simulated", database, results)
    print(
        "To open them on the dashboard, run the backend on this database (terminal 3):\n"
        f"  DATABASE_URL={database} MESSAGING_MODE=simulated MOCK_ATS_URL=http://127.0.0.1:8011 uvicorn app.main:app --port 8000"
    )
    return code


def main(argv: list[str] | None = None, *, ask=input) -> int:
    args = parse(argv)
    if args.list:
        for scenario in SCENARIOS:
            want = scenario.expected
            print(f"{scenario.name:<20} {want.source}/{want.signal}/{want.result.upper():<6} {scenario.summary}")
        return 0
    chosen = list(SCENARIOS) if args.all else [BY_NAME[args.scenario]]
    if args.live:
        from app.autopilot_live import run_live_matrix

        return run_live_matrix(chosen, yes=args.yes, ask=ask)
    return run_simulated_matrix(chosen)
