from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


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


class LLMProvider(Protocol):
    def stream(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        """Yield TextChunk items as text arrives, then one final TurnComplete.

        Implementations must not issue parallel tool calls.
        """
        ...

    async def classify(self, *, system: str, prompt: str, choices: list[str]) -> str:
        """One-shot decision: return exactly one of `choices`."""
        ...