"""In-process scheduler for nudges, retries, and calls that are due."""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler

from app.db import get_session
from app.workflow import run_due

_scheduler: BackgroundScheduler | None = None


def _tick() -> None:
    with get_session() as session:
        run_due(session)


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(_tick, "interval", seconds=15, id="due", replace_existing=True, max_instances=1)
    _scheduler.start()


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None
