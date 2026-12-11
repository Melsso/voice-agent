import asyncio
from types import SimpleNamespace
from typing import Any

from contracts import EventBase, Narration

from orchestrator.llm.base import Message, ToolCall, ToolResult, ToolSpec
from orchestrator.runtime_control import ResumeInfo


def user(text: str) -> Message:
    return Message(role="user", text=text)


def assistant(text: str) -> Message:
    return Message(role="assistant", text=text)


def tool_call(call_id: str, name: str = "snapshot") -> Message:
    return Message(
        role="assistant",
        tool_calls=[ToolCall(id=call_id, name=name, arguments={})],
    )


def tool_result(call_id: str, content: str = "ok") -> Message:
    return Message(
        role="user",
        tool_results=[ToolResult(call_id=call_id, content=content)],
    )


class FakePublisher:
    def __init__(self, log: list[str] | None = None) -> None:
        self.log = log if log is not None else []
        self.events: list[EventBase] = []

    async def publish(self, event: EventBase) -> None:
        self.events.append(event)
        if isinstance(event, Narration):
            self.log.append(f"narration:{event.text}")


class FakeRuntime:
    def __init__(
        self,
        log: list[str] | None = None,
        resume_info: ResumeInfo | None = None,
    ) -> None:
        self.log = log if log is not None else []
        self.resume_info = resume_info or ResumeInfo()
        self.paused = False
        self.stopped = False

    async def pause(self) -> None:
        self.paused = True

    async def resume(self) -> ResumeInfo:
        self.paused = False
        return self.resume_info

    async def stop(self) -> None:
        self.stopped = True

    async def reset(self, *, pacing: bool) -> None:
        return None

    async def ack(self, seq: int) -> None:
        self.log.append(f"ack:{seq}")


class FakeSpeech:
    def __init__(self, log: list[str] | None = None, present: bool = False) -> None:
        self.log = log if log is not None else []
        self.present = present

    async def available(self, session_id: str) -> bool:
        return self.present

    async def flush(self, session_id: str, run_id: str) -> None:
        return None

    async def wait_idle(self, session_id: str, run_id: str) -> bool:
        self.log.append("wait_idle")
        return True


class FakeTools:
    def __init__(self, hold: bool = False) -> None:
        self.hold = hold
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls: list[str] = []

    async def list_tools(self) -> list[ToolSpec]:
        return []

    async def call(
        self,
        name: str,
        arguments: dict[str, Any],
        on_progress: Any = None,
    ) -> tuple[str, bool]:
        self.calls.append(name)
        self.started.set()
        if self.hold:
            await self.release.wait()
        return '{"title": "Example Domain"}', False


class FakeSessions:
    def __init__(self, tools: FakeTools, runtime: FakeRuntime) -> None:
        self.handle = SimpleNamespace(tools=tools, runtime=runtime)

    def peek(self, session_id: str) -> Any:
        return self.handle

    async def require(self, session_id: str) -> Any:
        return self.handle