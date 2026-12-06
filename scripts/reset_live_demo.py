"""Reset before a live demo. Usage: python scripts/reset_live_demo.py --yes

Backs up the live database to data/backups/<timestamp>.db, cancels open checks, empties every table
(in place, so a running server keeps working), re-imports candidates without starting checks, clears the
mock ATS inbox, runs the live doctor, and prints READY or NOT READY. Without --yes it changes nothing.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app.client_config import list_clients  # noqa: E402
from app.clock import now  # noqa: E402
from app.models import Candidate, Check  # noqa: E402
from app.states import TERMINAL, transition  # noqa: E402

DEFAULT_MOCK_ATS = "http://127.0.0.1:8001"
BACKUPS = ROOT / "data" / "backups"


def clear_mock_ats() -> int:
    base = (os.getenv("MOCK_ATS_URL") or DEFAULT_MOCK_ATS).rstrip("/")
    try:
        response = httpx.post(f"{base}/ats/clear", timeout=5)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        print(f"Could not clear the mock ATS at {base}: {exc}. Is it running (uvicorn mock_ats.server:app --port 8001)?")
        return 1
    print(f"Mock ATS at {base}: cleared {response.json().get('cleared', 0)} updates.")
    return 0


def doctor_live() -> tuple[str, int]:
    from app.doctor import run

    env = {**{k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}, **os.environ}
    return run(env, live=True)


def database_file(url: str) -> Path | None:
    if not url.startswith("sqlite:///") or url in {"sqlite:///", "sqlite:///:memory:"}:
        return None
    path = Path(url.removeprefix("sqlite:///"))
    return path if path.is_absolute() else ROOT / path


def backup(path: Path, backups: Path) -> Path:
    """SQLite's online backup copies a consistent snapshot even while the server is writing."""
    backups.mkdir(parents=True, exist_ok=True)
    target = backups / f"{now():%Y%m%d-%H%M%S}.db"
    with sqlite3.connect(path) as source, sqlite3.connect(target) as copy:
        source.backup(copy)
    return target


def cancel_open_checks(session: Session) -> int:
    open_checks = [check for check in session.exec(select(Check)).all() if check.state not in TERMINAL]
    for check in open_checks:
        transition(session, check, "cancelled", "demo_reset")
    session.commit()
    return len(open_checks)


def empty_tables(engine) -> None:
    with engine.begin() as conn:
        for table in reversed(SQLModel.metadata.sorted_tables):
            conn.execute(table.delete())


def reimport(session: Session) -> int:
    from app.workflow import import_workbook

    for client in list_clients():
        import_workbook(session, client.client_id, only=set())
    return len(session.exec(select(Candidate)).all())


def main(argv: list[str] | None = None, *, backups: Path = BACKUPS) -> int:
    argv = sys.argv[1:] if argv is None else argv
    url = os.getenv("DATABASE_URL") or "sqlite:///data/refcheck.db"
    path = database_file(url)
    if "--yes" not in argv:
        print(f"This backs up and then wipes {path or url}. Nothing was changed. Run again with --yes.")
        return 2
    if path is None:
        print(f"DATABASE_URL must point to a SQLite file to reset it; got {url!r}.")
        return 2
    import app.models  # noqa: F401  registers every table

    problems: list[str] = []
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)
    print(f"Backed up {path.name} to {backup(path, backups)}")
    with Session(engine) as session:
        print(f"Cancelled {cancel_open_checks(session)} open check(s)")
    empty_tables(engine)
    print(f"Emptied every table in {path.name}")
    with Session(engine) as session:
        print(f"Re-imported {reimport(session)} candidates (no checks started)")
    engine.dispose()
    if clear_mock_ats() != 0:
        problems.append("mock ATS inbox not cleared")
    text, code = doctor_live()
    print(text)
    if code != 0:
        problems.append("doctor --live failed")
    if problems:
        print(f"\nNOT READY: {'; '.join(problems)}.")
        return 1
    print("\nREADY for the live demo.")
    return 0


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    sys.exit(main())
