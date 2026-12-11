import asyncio
from collections.abc import AsyncIterator
from typing import Any, cast

from contracts import RunFinished, RunState, RunStatus, StateChanged, ToolCalled

from orchestrator.config import Settings
from orchestrator.control import RunControl
from orchestrator.executor import RUN_ENDED_NOTE, Executor
from orchestrator.llm.base import (
    LLMProvider,
    Message,
    StreamItem,
    TextChunk,
    ToolSpec,
    TurnComplete,
)
from orchestrator.llm.fake_provider import FakeProvider
from orchestrator.runtime_control import ResumeInfo
from tests.fakes import (
    FakePublisher,
    FakeRuntime,
    FakeSessions,
    FakeSpeech,
    FakeTools,
    user,
)


class SlowProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def stream(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        self.calls += 1
        for word in ("one ", "two ", "three "):
            await asyncio.sleep(0.05)
            yield TextChunk(word)
        yield TurnComplete(Message(role="assistant", text="one two three "))

    async def classify(self, *, system: str, prompt: str, choices: list[str]) -> str:
        return choices[0]


def make_executor(
    provider: LLMProvider,
    tools: FakeTools,
    runtime: FakeRuntime,
    speech: FakeSpeech,
    publisher: FakePublisher,
) -> Executor:
    return Executor(
        provider,
        cast(Any, FakeSessions(tools, runtime)),
        cast(Any, speech),
        cast(Any, publisher),
        Settings(),
    )


def test_a_full_run_leaves_a_valid_history() -> None:
    async def scenario() -> tuple[list[Message], FakePublisher]:
        publisher = FakePublisher()
        executor = make_executor(
            FakeProvider(), FakeTools(), FakeRuntime(), FakeSpeech(), publisher
        )
        history: list[Message] = []
        await executor.run(
            session_id="s",
            run_id="r",
            history=history,
            text="open example.com",
            control=RunControl(),
        )
        return history, publisher

    history, publisher = asyncio.run(scenario())

    assert [m.role for m in history] == [
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert history[1].tool_calls[0].id == history[2].tool_results[0].call_id
    assert history[-1].text == "All done. The page is titled Example Domain."
    assert [e.name for e in publisher.events if isinstance(e, ToolCalled)] == [
        "open_tab",
        "snapshot",
    ]
    last = publisher.events[-1]
    assert isinstance(last, RunFinished)
    assert last.status == RunStatus.COMPLETED


def test_pausing_during_generation_discards_the_turn_and_regenerates_after_resume() -> None:
    async def scenario() -> tuple[SlowProvider, list[Message], FakePublisher]:
        provider = SlowProvider()
        publisher = FakePublisher()
        executor = make_executor(
            provider, FakeTools(), FakeRuntime(), FakeSpeech(), publisher
        )
        history: list[Message] = []
        control = RunControl()
        task = asyncio.create_task(
            executor.run(
                session_id="s",
                run_id="r",
                history=history,
                text="hi",
                control=control,
            )
        )

        await asyncio.sleep(0.08)
        await executor.pause(session_id="s", run_id="r", control=control)
        await asyncio.sleep(0.3)
        assert not task.done()

        await executor.resume(session_id="s", run_id="r", control=control)
        await asyncio.wait_for(task, timeout=2)
        return provider, history, publisher

    provider, history, publisher = asyncio.run(scenario())

    assert provider.calls == 2
    assert [m.role for m in history] == ["user", "assistant"]
    assert history[-1].text == "one two three "
    assert any(
        isinstance(e, StateChanged) and e.state == RunState.PAUSED
        for e in publisher.events
    )


def test_cancelling_during_a_tool_keeps_the_history_valid() -> None:
    async def scenario() -> tuple[list[Message], FakePublisher, FakeRuntime, Any]:
        tools = FakeTools(hold=True)
        runtime = FakeRuntime()
        publisher = FakePublisher()
        executor = make_executor(FakeProvider(), tools, runtime, FakeSpeech(), publisher)
        history: list[Message] = []
        task = asyncio.create_task(
            executor.run(
                session_id="s",
                run_id="r",
                history=history,
                text="open example.com",
                control=RunControl(),
            )
        )

        await asyncio.wait_for(tools.started.wait(), timeout=3)
        task.cancel()
        await asyncio.sleep(0.05)
        tools.release.set()
        outcome = await asyncio.gather(task, return_exceptions=True)
        return history, publisher, runtime, outcome[0]

    history, publisher, runtime, outcome = asyncio.run(scenario())

    assert isinstance(outcome, asyncio.CancelledError)
    assert runtime.stopped
    assert [m.role for m in history] == ["user", "assistant", "user", "assistant"]
    assert history[1].tool_calls[0].id == history[2].tool_results[0].call_id
    assert history[-1].text == RUN_ENDED_NOTE
    last = publisher.events[-1]
    assert isinstance(last, RunFinished)
    assert last.status == RunStatus.CANCELLED


def test_resume_tells_the_model_when_the_page_changed() -> None:
    async def scenario() -> tuple[RunControl, list[Message], FakePublisher]:
        runtime = FakeRuntime(
            resume_info=ResumeInfo(changed=True, url="https://changed.example/")
        )
        publisher = FakePublisher()
        executor = make_executor(
            FakeProvider(), FakeTools(), runtime, FakeSpeech(), publisher
        )
        control = RunControl()
        await executor.pause(session_id="s", run_id="r", control=control)
        await executor.resume(session_id="s", run_id="r", control=control)

        history = [user("go")]
        Executor._attach_note(history, control)
        return control, history, publisher

    control, history, publisher = asyncio.run(scenario())

    assert "https://changed.example/" in history[-1].text
    assert control.pending_note is None
    assert [e.state for e in publisher.events if isinstance(e, StateChanged)] == [
        RunState.PAUSED,
        RunState.THINKING,
    ]