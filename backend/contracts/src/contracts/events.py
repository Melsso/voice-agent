from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter


class RunState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    ACTING = "acting"
    SPEAKING = "speaking"
    PAUSED = "paused"


class RunStatus(StrEnum):
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"
    MAX_STEPS = "max_steps"


class EventBase(BaseModel):
    session_id: str
    run_id: str | None = None
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))


class StateChanged(EventBase):
    type: Literal["state_changed"] = "state_changed"
    state: RunState


class RunStarted(EventBase):
    type: Literal["run_started"] = "run_started"
    text: str


class UserMessage(EventBase):
    type: Literal["user_message"] = "user_message"
    text: str


class TextDelta(EventBase):
    type: Literal["text_delta"] = "text_delta"
    text: str


class Narration(EventBase):
    type: Literal["narration"] = "narration"
    text: str


class SpeechBarrier(EventBase):
    type: Literal["speech_barrier"] = "speech_barrier"
    token: str


class ToolCalled(EventBase):
    type: Literal["tool_called"] = "tool_called"
    call_id: str
    name: str
    arguments: dict[str, Any]


class ToolResulted(EventBase):
    type: Literal["tool_result"] = "tool_result"
    call_id: str
    name: str
    content: str
    is_error: bool = False


class RunFinished(EventBase):
    type: Literal["run_finished"] = "run_finished"
    status: RunStatus
    message: str | None = None


class ErrorEvent(EventBase):
    type: Literal["error"] = "error"
    message: str


Event = Annotated[
    StateChanged
    | RunStarted
    | UserMessage
    | TextDelta
    | Narration
    | SpeechBarrier
    | ToolCalled
    | ToolResulted
    | RunFinished
    | ErrorEvent,
    Field(discriminator="type"),
]
event_adapter: TypeAdapter[Event] = TypeAdapter(Event)