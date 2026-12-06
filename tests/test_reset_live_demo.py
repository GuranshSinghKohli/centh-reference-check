"""scripts/reset_live_demo.py --yes, always against a temporary database."""

import sqlite3

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Candidate, Check, Event
from scripts import reset_live_demo


@pytest.fixture
def live_db(tmp_path, monkeypatch):
    """A file database with one open check for CAN-1001, standing in for data/live-vapi.db."""
    from app.workflow import import_workbook

    path = tmp_path / "live.db"
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        import_workbook(session, "sunrise_staffing", only={"CAN-1001"})
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    return path


@pytest.fixture
def outside(monkeypatch):
    """Record the mock ATS clear and the doctor run instead of making network calls."""
    calls = {"cleared": 0, "doctor": 0}

    def clear():
        calls["cleared"] += 1
        return 0

    def doctor():
        calls["doctor"] += 1
        return "All checks passed.", 0

    monkeypatch.setattr(reset_live_demo, "clear_mock_ats", clear)
    monkeypatch.setattr(reset_live_demo, "doctor_live", doctor)
    return calls


def _rows(path, sql):
    with sqlite3.connect(path) as conn:
        return conn.execute(sql).fetchall()


def test_refuses_without_yes_and_touches_nothing(live_db, outside, tmp_path, capsys):
    before = live_db.read_bytes()
    assert reset_live_demo.main([], backups=tmp_path / "backups") == 2
    assert "--yes" in capsys.readouterr().out
    assert live_db.read_bytes() == before
    assert not (tmp_path / "backups").exists()
    assert outside == {"cleared": 0, "doctor": 0}


def test_yes_backs_up_cancels_wipes_reimports_clears_and_checks(live_db, outside, tmp_path, capsys):
    backups = tmp_path / "backups"
    assert reset_live_demo.main(["--yes"], backups=backups) == 0
    out = capsys.readouterr().out
    (backup,) = backups.glob("*.db")
    assert backup.name == "20261209-150000.db"
    assert _rows(backup, "SELECT state FROM checks") == [("awaiting_references",)]
    assert _rows(live_db, "SELECT count(*) FROM checks") == [(0,)]
    assert _rows(live_db, "SELECT count(*) FROM events") == [(0,)]
    assert _rows(live_db, "SELECT count(*) FROM candidates")[0][0] >= 10
    assert outside == {"cleared": 1, "doctor": 1}
    assert "Cancelled 1 open check" in out
    assert out.rstrip().endswith("READY for the live demo.")


def test_open_checks_are_cancelled_with_an_event_before_the_wipe(live_db):
    engine = create_engine(f"sqlite:///{live_db}")
    with Session(engine) as session:
        assert reset_live_demo.cancel_open_checks(session) == 1
        check = session.exec(select(Check)).one()
        assert check.state == "cancelled"
        assert session.exec(select(Event).where(Event.type == "state_changed")).all()[-1].payload["reason"] == "demo_reset"
        assert reset_live_demo.cancel_open_checks(session) == 0
    engine.dispose()


def test_not_ready_when_the_doctor_or_the_mock_ats_fails(live_db, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(reset_live_demo, "clear_mock_ats", lambda: 1)
    monkeypatch.setattr(reset_live_demo, "doctor_live", lambda: ("Twilio: FAIL", 1))
    assert reset_live_demo.main(["--yes"], backups=tmp_path / "backups") == 1
    out = capsys.readouterr().out
    assert "NOT READY" in out and "mock ATS inbox not cleared" in out and "doctor --live failed" in out
    assert _rows(live_db, "SELECT count(*) FROM checks") == [(0,)]


def test_refuses_a_database_that_is_not_a_sqlite_file(monkeypatch, outside, tmp_path, capsys):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    assert reset_live_demo.main(["--yes"], backups=tmp_path / "backups") == 2
    assert "SQLite file" in capsys.readouterr().out


def test_the_wipe_keeps_the_same_file_for_a_running_server(live_db, outside, tmp_path):
    inode = live_db.stat().st_ino
    reset_live_demo.main(["--yes"], backups=tmp_path / "backups")
    assert live_db.stat().st_ino == inode
    engine = create_engine(f"sqlite:///{live_db}")
    with Session(engine) as session:
        assert session.exec(select(Candidate).where(Candidate.candidate_id == "CAN-1001")).one()
    engine.dispose()
