"""FastAPI entrypoint."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

from app.db import init_db
from app.scheduler import start_scheduler, stop_scheduler
from app.web import router

load_dotenv()


@asynccontextmanager
async def _lifespan(app: FastAPI):
    init_db()
    if os.getenv("SCHEDULER_ENABLED", "1") == "1":
        start_scheduler()
        yield
        stop_scheduler()
    else:
        yield


def create_app() -> FastAPI:
    init_db()
    application = FastAPI(title="Centh Reference Check", lifespan=_lifespan)
    application.include_router(router)
    return application


app = create_app()
