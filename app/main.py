"""FastAPI entrypoint."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import router as api_router
from app.channels.sms import messaging_mode, test_phone
from app.db import init_db
from app.scheduler import start_scheduler, stop_scheduler
from app.urls import twilio_sms_webhook_url, vapi_webhook_url
from app.web import router

load_dotenv()


def startup_banner() -> list[str]:
    return [
        f"MESSAGING_MODE={messaging_mode()}; every SMS and call goes to TEST_PHONE {test_phone()}",
        f"Twilio SMS webhook (set on your Twilio number): {twilio_sms_webhook_url()}",
        f"Vapi server URL (sent with each call): {vapi_webhook_url()}",
    ]


@asynccontextmanager
async def _lifespan(app: FastAPI):
    init_db()
    for line in startup_banner():
        logging.getLogger("uvicorn.error").info(line)
    if os.getenv("SCHEDULER_ENABLED", "1") == "1":
        start_scheduler()
        yield
        stop_scheduler()
    else:
        yield


def frontend_origins() -> list[str]:
    raw = os.getenv("FRONTEND_ORIGIN", "").strip() or "http://localhost:3000"
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


def create_app() -> FastAPI:
    init_db()
    application = FastAPI(title="Centh Reference Check", lifespan=_lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_origins(),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    application.include_router(api_router)
    application.include_router(router)
    return application


app = create_app()
