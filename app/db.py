"""SQLite engine. Tests pass sqlite:// and share one in-memory database."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

engine = None


def init_db(url: str | None = None) -> None:
    global engine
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
