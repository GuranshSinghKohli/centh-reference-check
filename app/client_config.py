"""Client YAML loaded into Pydantic. Workflow code reads this, never a client name."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


CLIENTS_DIR = Path(__file__).resolve().parent.parent / "clients"


class CallWindow(BaseModel):
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=1, le=24)
    weekdays_only: bool = True

    @model_validator(mode="after")
    def end_after_start(self) -> "CallWindow":
        if self.end_hour <= self.start_hour:
            raise ValueError("call_window.end_hour must be after start_hour")
        return self


class Question(BaseModel):
    id: str
    text: str
    follow_up_hint: str = ""
    required: bool = True


class AtsConfig(BaseModel):
    type: str
    endpoint: str
    send_on: list[str]

    @field_validator("type")
    @classmethod
    def known_type(cls, value: str) -> str:
        if value not in {"bullhorn", "vms"}:
            raise ValueError("ats.type must be bullhorn or vms")
        return value


class ConfidenceThresholds(BaseModel):
    high_min: int = 70
    medium_min: int = 40

    @model_validator(mode="after")
    def ordered(self) -> "ConfidenceThresholds":
        if not (0 <= self.medium_min < self.high_min <= 100):
            raise ValueError("confidence thresholds must satisfy 0 <= medium < high <= 100")
        return self


class ClientConfig(BaseModel):
    client_id: str
    display_name: str
    eligible_stages: list[str]
    references_required: int = Field(ge=1, le=6)
    require_supervisor: bool = False
    max_years_since_worked_together: int | None = None
    candidate_channels: list[str]
    reference_channels: list[str]
    max_collect_attempts: int = Field(ge=1, le=10)
    max_contact_attempts: int = Field(ge=1, le=10)
    max_call_attempts: int = Field(ge=1, le=10)
    retry_delay_minutes: int = Field(default=15, ge=1, le=24 * 60)
    call_window: CallWindow
    disclose_ai_and_recording: bool = True
    questions: list[Question]
    ats: AtsConfig
    confidence: ConfidenceThresholds = Field(default_factory=ConfidenceThresholds)
    mixed_signal: Literal["clear", "review"] = "clear"
    date_mismatch: Literal["review", "flag"] = "review"

    @model_validator(mode="after")
    def unique_questions(self) -> "ClientConfig":
        ids = [q.id for q in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("question ids must be unique")
        if not self.eligible_stages:
            raise ValueError("eligible_stages cannot be empty")
        return self


def load_client(client_id: str) -> ClientConfig:
    path = CLIENTS_DIR / f"{client_id}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"No client config for {client_id}")
    raw = yaml.safe_load(path.read_text())
    config = ClientConfig.model_validate(raw)
    if config.client_id != client_id:
        raise ValueError(f"{path.name} declares client_id {config.client_id}")
    return config


def list_clients() -> list[ClientConfig]:
    configs = []
    for path in sorted(CLIENTS_DIR.glob("*.yaml")):
        configs.append(load_client(path.stem))
    return configs
