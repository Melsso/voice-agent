import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

from contracts.keys import DEFAULT_SESSION_ID


class StartRun(BaseModel):
    type: Literal["start_run"] = "start_run"
    session_id: str = DEFAULT_SESSION_ID
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    text: str


class UserInput(BaseModel):
    type: Literal["user_input"] = "user_input"
    session_id: str = DEFAULT_SESSION_ID
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    text: str
    source: Literal["voice", "text"] = "text"


class CancelRun(BaseModel):
    type: Literal["cancel_run"] = "cancel_run"
    session_id: str = DEFAULT_SESSION_ID


class PauseRun(BaseModel):
    type: Literal["pause_run"] = "pause_run"
    session_id: str = DEFAULT_SESSION_ID
    reason: Literal["user", "voice"] = "user"


class ResumeRun(BaseModel):
    type: Literal["resume_run"] = "resume_run"
    session_id: str = DEFAULT_SESSION_ID


Command = Annotated[
    StartRun | UserInput | CancelRun | PauseRun | ResumeRun,
    Field(discriminator="type"),
]
command_adapter: TypeAdapter[Command] = TypeAdapter(Command)