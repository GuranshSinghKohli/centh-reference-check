"""SQLite engine. Tests pass sqlite:// and share one in-memory database."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

engine = None


def init_db(url: str | None = None) -> None:
    global engine
    import app.models  # noqa: F401  registers every table on SQLModel.metadata

    if engine is not None:
        SQLModel.metadata.create_all(engine)
        return
    url = url or os.getenv("DATABASE_URL", "sqlite:///data/refcheck.db")
    if url.startswith("sqlite:///data/"):
        os.makedirs("data", exist_ok=True)
    connect_args = {"check_same_thread": False}
    if url in {"sqlite://", "sqlite:///:memory:"}:
        engine = create_engine(url, connect_args=connect_args, poolclass=StaticPool)
    else:
        engine = create_engine(url, connect_args=connect_args)
    SQLModel.metadata.create_all(engine)
    _add_missing_columns(engine)


def _add_missing_columns(engine) -> None:
    """create_all never alters an existing table; add new nullable columns so a local database survives upgrades."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing or not column.nullable or column.primary_key:
                    continue
                kind = column.type.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}'))


def reset_db() -> None:
    global engine
    if engine is not None:
        SQLModel.metadata.drop_all(engine)
        engine.dispose()
        engine = None


@contextmanager
def get_session() -> Iterator[Session]:
    if engine is None:
        init_db()
    with Session(engine) as session:
        yield session
