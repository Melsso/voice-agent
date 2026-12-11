import re
from typing import Literal

from pydantic import BaseModel

_SESSION_ID = re.compile(r"[0-9a-f]{32}")

LEASE_SECONDS = 15
HEARTBEAT_SECONDS = 5

STARTING_TTL_SECONDS = 200
STOPPING_TTL_SECONDS = 60
FAILED_TTL_SECONDS = 30
RECORD_TTL_SECONDS = 120

SessionState = Literal["starting", "ready", "stopping", "failed"]


def is_valid_session_id(value: str) -> bool:
    return _SESSION_ID.fullmatch(value) is not None


def session_key(session_id: str) -> str:
    return f"session:{session_id}"


def session_alive_key(session_id: str) -> str:
    return f"session:{session_id}:alive"


def session_owner_key(session_id: str) -> str:
    return f"session:{session_id}:owner"


class SessionInfo(BaseModel):
    session_id: str
    state: SessionState
    owner: str
    generation: str = ""
    browser_url: str = ""
    runtime_url: str = ""
    vnc_password: str = ""
    error: str | None = None

    @property
    def ready(self) -> bool:
        return self.state == "ready"