"""Per-client configuration. Onboarding a new client = adding one YAML file in clients/.

Everything that legitimately differs between clients lives here; the workflow code reads it
and never branches on a client's name.
"""
import os
from functools import lru_cache

import yaml
from pydantic import BaseModel, Field

CLIENTS_DIR = os.environ.get("REFCHECK_CLIENTS", os.path.join(os.path.dirname(__file__), "..", "clients"))


class Question(BaseModel):
    id: str
    text: str
    follow_up_hint: str | None = None   # what to probe if the answer is vague
    required: bool = True


class CallWindow(BaseModel):
    start_hour: int = 9                 # in the reference's local time
    end_hour: int = 18
    weekdays_only: bool = True


class AtsConfig(BaseModel):
    type: str = "bullhorn_mock"         # which payload mapper to use
    endpoint: str = "http://localhost:8001/ats/events"
    send_on: list[str] = Field(default_factory=lambda: ["check_started", "check_completed", "check_failed", "check_cancelled"])


class ClientConfig(BaseModel):
    client_id: str
    name: str
    eligible_stages: list[str] = Field(default_factory=lambda: ["Selected"])
    references_required: int = 2
    require_supervisor: bool = False
    max_years_since_worked_together: int | None = None
    candidate_channels: list[str] = Field(default_factory=lambda: ["email", "sms"])   # preference order
    reference_channels: list[str] = Field(default_factory=lambda: ["sms", "email"])
    max_collect_attempts: int = 3
    max_contact_attempts: int = 3
    max_call_attempts: int = 3
    call_window: CallWindow = Field(default_factory=CallWindow)
    disclose_ai_and_recording: bool = True
    questions: list[Question]
    ats: AtsConfig = Field(default_factory=AtsConfig)


@lru_cache
def load_clients() -> dict[str, ClientConfig]:
    clients = {}
    for fname in sorted(os.listdir(CLIENTS_DIR)):
        if fname.endswith((".yaml", ".yml")):
            with open(os.path.join(CLIENTS_DIR, fname)) as f:
                cfg = ClientConfig(**yaml.safe_load(f))
            clients[cfg.client_id] = cfg
    return clients


def get_client(client_id: str) -> ClientConfig:
    clients = load_clients()
    if client_id not in clients:
        raise KeyError(f"Unknown client '{client_id}'. Known: {list(clients)}")
    return clients[client_id]
