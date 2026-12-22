import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, SecretStr, TypeAdapter
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
MAX_TEXT_CHARS = 500


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    pack: str = "espocrm"
    packs_dir: Path = BACKEND_DIR / "packs"
    ui_dist: Path = BACKEND_DIR.parent / "ui" / "dist"
    visitor_calls_per_hour: int = 80
    daily_calls: int = 200
    total_calls: int = 400
    session_ttl_s: int = 600
    visitor_calls_per_day: int = 100
    guard: bool = True
    stop_window_s: float = 1.0

    screencast_quality: int = 60
    screencast_max_fps: int = 10
    visual_lead_ms: int = 300
    settle_timeout_s: float = 15.0
    settle_quiet_ms: int = 400

    voice: Literal["server", "off"] = "server"
    stt_device: Literal["auto", "mps", "cpu"] = "auto"
    stt_model: str = "small.en"
    tts_voice: Path = BACKEND_DIR / "voices" / "en_US-lessac-medium.onnx"

    llm: str = "auto"
    llm_model: str = "claude-haiku-5-5"
    llm_max_tokens: int = 1024
    llm_calls_per_hour: int = 200
    max_tool_calls: int = 40
    anthropic_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AGENT_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"),
    )


@dataclass
class Pack:
    name: str
    start_url: str
    allowed_hosts: list[str]
    routes: list[str]
    record_regex: str | None = None
    knowledge: str = ""
    login_button: str | None = "Login"
    viewport: tuple[int, int] = (1280, 720)
    commit_button: str = r"^(Save|Create)$"
    destructive: str = r"(?i)^(merge|mass update|export|import|send|unlink)\b"
    removal: str = r"(?i)^(remove|delete)\b"
    suggestion: str = ".autocomplete-suggestion"
    clear_selector: str = '[data-action="clearLink"]'
    names: list[tuple[str, str]] = field(default_factory=list)
    duplicate_text: str = "might already exist"
    toast: str = ".alert"
    popover: str = ".popover"
    modal: str = ".modal-dialog"
    field_error: str = ".has-error"
    hide_from_observe: list[str] = field(default_factory=list)

    def host_allowed(self, hostname: str | None) -> bool:
        return hostname is not None and hostname.lower() in {h.lower() for h in self.allowed_hosts}

    def route_allowed(self, route: str) -> bool:
        return any(re.search(pattern, route) for pattern in self.routes)

    def is_commit(self, role: str, name: str) -> bool:
        return role == "button" and re.search(self.commit_button, name) is not None

    def is_destructive(self, name: str) -> bool:
        return re.search(self.destructive, name) is not None

    def is_removal(self, name: str) -> bool:
        return re.search(self.removal, name) is not None


class RateLimited(Exception):
    pass


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpeechStart(_Message):
    type: Literal["speech_start"] = "speech_start"


class SpeechEnd(_Message):
    type: Literal["speech_end"] = "speech_end"


class SpeakDone(_Message):
    type: Literal["speak_done"] = "speak_done"
    id: str


class UserInput(_Message):
    type: Literal["user_input"] = "user_input"
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)


class Pause(_Message):
    type: Literal["pause"] = "pause"


class Resume(_Message):
    type: Literal["resume"] = "resume"


class Stop(_Message):
    type: Literal["stop"] = "stop"


ClientMessage = Annotated[
    SpeechStart | SpeechEnd | SpeakDone | UserInput | Pause | Resume | Stop,
    Field(discriminator="type"),
]
client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)

StateValue = Literal["idle", "thinking", "acting", "speaking", "held", "paused"]
EffectValue = Literal["observe", "edit", "commit", "destructive"]
ActionStatus = Literal["started", "done", "aborted", "error"]


class SessionStatus(_Message):
    type: Literal["session_status"] = "session_status"
    status: Literal["starting", "ready", "ended"]
    message: str | None = None
    voice: bool | None = None
    elapsed_s: int | None = None
    ttl_s: int | None = None


class State(_Message):
    type: Literal["state"] = "state"
    value: StateValue


class Transcript(_Message):
    type: Literal["transcript"] = "transcript"
    text: str


class AgentText(_Message):
    type: Literal["agent_text"] = "agent_text"
    delta: str
    turn: int


class Speak(_Message):
    type: Literal["speak"] = "speak"
    id: str
    text: str
    audio: str | None = None
    rate: int | None = None


class SpeakStop(_Message):
    type: Literal["speak_stop"] = "speak_stop"


class Action(_Message):
    type: Literal["action"] = "action"
    id: str
    tool: str
    args: dict[str, Any]
    effect: EffectValue
    status: ActionStatus
    summary: str | None = None
    ms: int | None = None
    confirm_ms: int | None = None


class Error(_Message):
    type: Literal["error"] = "error"
    message: str


class LlmStatus(_Message):
    type: Literal["llm_status"] = "llm_status"
    mode: Literal["live", "scripted"]
    reason: str | None = None
    resets_at: float | None = None


class History(_Message):
    type: Literal["history"] = "history"
    messages: list[dict[str, Any]]


ServerMessage = (
    SessionStatus
    | State
    | Transcript
    | AgentText
    | Speak
    | SpeakStop
    | Action
    | Error
    | LlmStatus
    | History
)
Emit = Callable[[ServerMessage], Awaitable[None]]


def to_json(message: ServerMessage) -> str:
    return message.model_dump_json(exclude_none=True)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False
    kind: str = ""


@dataclass
class Message:
    role: Literal["user", "assistant"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)


@dataclass(frozen=True)
class TextChunk:
    text: str


@dataclass(frozen=True)
class TurnComplete:
    message: Message


StreamItem = TextChunk | TurnComplete


@dataclass
class ToolOutcome:
    content: str
    summary: str = ""
    is_error: bool = False
    kind: str = ""
    outcome: str = "ok"
    halt: Literal["pause", "stop"] | None = None
