import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from typing import Any

import pytest

from app import agent as agent_module
from app.agent import (
    OMITTED,
    Agent,
    Inbox,
    Narrator,
    SentenceChunker,
    Utterance,
    is_affirmation,
)
from app.models import (
    AgentText,
    Error,
    Message,
    RateLimited,
    Speak,
    SpeakStop,
    State,
    StreamItem,
    TextChunk,
    ToolCall,
    ToolOutcome,
    ToolResult,
    ToolSpec,
    Transcript,
    TurnComplete,
)
from tests.support import Recorder, run, settled, wait_until


@pytest.mark.parametrize(
    "text",
    ["yes", "Yeah.", "okay, sounds good", "go ahead", "Yes please!", "save it", "that's right"],
)
def test_affirmations_are_recognised(text: str) -> None:
    assert is_affirmation(text)


@pytest.mark.parametrize(
    "text",
    ["no", "stop", "wait", "yes but change the name", "make it Bob", "", "okay actually wait"],
)
def test_other_speech_is_not_an_affirmation(text: str) -> None:
    assert not is_affirmation(text)


def test_chunker_splits_on_sentence_boundaries() -> None:
    chunker = SentenceChunker(min_chars=10)
    assert chunker.feed("I am opening the form. ") == ["I am opening the form."]
    assert chunker.feed("Now filling in the name") == []
    assert chunker.flush() == "Now filling in the name"
    assert chunker.flush() is None


def test_chunker_waits_for_the_minimum_length() -> None:
    chunker = SentenceChunker(min_chars=20)
    assert chunker.feed("Okay. Then I will do the next thing. ") == [
        "Okay. Then I will do the next thing."
    ]


def test_chunker_splits_on_newlines() -> None:
    chunker = SentenceChunker(min_chars=5)
    assert chunker.feed("first line\nsecond") == ["first line"]
    assert chunker.flush() == "second"


def test_inbox_collects_and_empties() -> None:
    async def scenario() -> None:
        inbox = Inbox()
        inbox.push(Utterance("a"))
        inbox.push(Utterance("b"))
        assert inbox.has_pending
        assert [u.text for u in inbox.peek()] == ["a", "b"]
        assert [u.text for u in inbox.take_all()] == ["a", "b"]
        assert not inbox.has_pending
        assert inbox.pushed == 2

    run(scenario())


def test_inbox_hold_releases_when_text_arrives() -> None:
    async def scenario() -> None:
        inbox = Inbox(hold_timeout_s=5)
        inbox.speech_start()
        waiting = asyncio.create_task(inbox.wait_released())
        await asyncio.sleep(0.01)
        assert not waiting.done()
        inbox.push(Utterance("hello"))
        assert await settled(waiting) == "ok"

    run(scenario())


def test_inbox_hold_expires_on_its_own() -> None:
    async def scenario() -> None:
        inbox = Inbox(hold_timeout_s=0.05)
        inbox.speech_start()
        assert await settled(inbox.wait_released()) == "ok"
        assert not inbox.speaking

    run(scenario())


def test_inbox_pause_and_stop_win_over_the_hold() -> None:
    async def scenario() -> None:
        inbox = Inbox(hold_timeout_s=5)
        inbox.speech_start()
        inbox.pause()
        assert await inbox.wait_released() == "paused"
        inbox.stop()
        assert await inbox.wait_released() == "stopped"

    run(scenario())


def test_inbox_raise_if_control() -> None:
    inbox = Inbox()
    inbox.raise_if_control()
    inbox.pause()
    with pytest.raises(agent_module.PauseRequested):
        inbox.raise_if_control()
    inbox.stop()
    with pytest.raises(agent_module.StopRequested):
        inbox.raise_if_control()


def test_narrator_speaks_in_order_and_finishes_on_done() -> None:
    async def scenario() -> None:
        recorder = Recorder()
        narrator = Narrator(recorder)
        recorder.narrator = narrator
        first = narrator.say("One.")
        second = narrator.say("Two.")
        assert await settled(first.wait_finished())
        assert await settled(second.wait_finished())
        assert [m.text for m in recorder.of(Speak)] == ["One.", "Two."]
        await settled(narrator.drain())
        assert not narrator.busy
        await narrator.close()

    run(scenario())


def test_narrator_stop_cancels_pending_speech() -> None:
    async def scenario() -> None:
        recorder = Recorder(auto_ack=False)
        narrator = Narrator(recorder)
        ticket = narrator.say("Long sentence that never finishes.")
        await settled(ticket.wait_started())
        narrator.stop()
        assert await settled(ticket.wait_finished()) is False
        await wait_until(lambda: bool(recorder.of(SpeakStop)))
        assert not narrator.busy
        await narrator.close()

    run(scenario())


def test_narrator_gives_up_waiting_for_a_silent_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_module, "SPEAK_TIMEOUT_BASE_S", 0.05)
    monkeypatch.setattr(agent_module, "SPEAK_TIMEOUT_PER_WORD_S", 0.0)

    async def scenario() -> None:
        recorder = Recorder(auto_ack=False)
        narrator = Narrator(recorder)
        ticket = narrator.say("Nobody answers.")
        assert await settled(ticket.wait_finished()) is True
        await narrator.close()

    run(scenario())


class ScriptedLLM:
    def __init__(self, turns: list[Message]) -> None:
        self._turns = list(turns)
        self.seen: list[list[Message]] = []

    async def stream(
        self,
        *,
        system: Sequence[str],
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        self.seen.append([Message(m.role, m.text, m.tool_calls, m.tool_results) for m in messages])
        turn = self._turns.pop(0) if self._turns else Message(role="assistant", text="Done.")
        if turn.text:
            yield TextChunk(turn.text)
        yield TurnComplete(turn)


class RaisingLLM:
    async def stream(
        self,
        *,
        system: Sequence[str],
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        raise RateLimited("The demo limit was reached.")
        yield TextChunk("")


class StubTools:
    def __init__(self, outcomes: list[ToolOutcome] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._outcomes = list(outcomes or [])
        self.before_first: Callable[[], Awaitable[None]] | None = None

    def specs(self) -> list[ToolSpec]:
        return []

    async def call(self, name: str, args: dict[str, Any]) -> ToolOutcome:
        self.calls.append((name, args))
        if len(self.calls) == 1 and self.before_first is not None:
            await self.before_first()
        if self._outcomes:
            return self._outcomes.pop(0)
        return ToolOutcome("page", "ok", kind="observe")


def tool_turn(call_id: str, name: str = "observe") -> Message:
    return Message(role="assistant", tool_calls=[ToolCall(call_id, name, {})])


def build_agent(llm: Any, tools: StubTools, max_tool_calls: int = 40) -> tuple[Agent, Recorder]:
    recorder = Recorder()
    narrator = Narrator(recorder)
    recorder.narrator = narrator
    agent = Agent(
        llm=llm,
        toolbox=tools,
        inbox=Inbox(hold_timeout_s=0.2),
        narrator=narrator,
        emit=recorder,
        system=["system"],
        max_tool_calls=max_tool_calls,
    )
    return agent, recorder


def states(recorder: Recorder) -> list[str]:
    return [m.value for m in recorder.of(State)]


def test_agent_runs_tools_then_answers() -> None:
    async def scenario() -> None:
        llm = ScriptedLLM([tool_turn("c1"), Message(role="assistant", text="All done here.")])
        tools = StubTools()
        agent, recorder = build_agent(llm, tools)
        await agent.on_user_text("do something")
        await wait_until(lambda: states(recorder)[-1:] == ["idle"] and len(tools.calls) == 1)
        assert recorder.of(Transcript)[0].text == "do something"
        assert "".join(m.delta for m in recorder.of(AgentText)) == "All done here."
        assert [m.text for m in recorder.of(Speak)] == ["All done here."]
        assert "thinking" in states(recorder)
        assert "acting" in states(recorder)
        await agent.stop()

    run(scenario())


def test_agent_ignores_blank_input() -> None:
    async def scenario() -> None:
        agent, recorder = build_agent(ScriptedLLM([]), StubTools())
        await agent.on_user_text("   ")
        assert recorder.messages == []
        await agent.stop()

    run(scenario())


def test_agent_stops_calling_tools_at_the_limit() -> None:
    async def scenario() -> None:
        llm = ScriptedLLM([tool_turn(f"c{i}") for i in range(10)])
        tools = StubTools()
        agent, recorder = build_agent(llm, tools, max_tool_calls=2)
        await agent.on_user_text("loop")
        await wait_until(lambda: states(recorder)[-1:] == ["idle"])
        assert len(tools.calls) == 2
        limit_results = [
            r.content for m in agent.history for r in m.tool_results if "limit" in r.content
        ]
        assert limit_results
        await agent.stop()

    run(scenario())


def test_agent_keeps_only_recent_observations() -> None:
    async def scenario() -> None:
        turns = [tool_turn(f"c{i}") for i in range(4)] + [Message(role="assistant", text="Done.")]
        llm = ScriptedLLM(turns)
        agent, recorder = build_agent(llm, StubTools())
        await agent.on_user_text("look around")
        await wait_until(lambda: states(recorder)[-1:] == ["idle"] and len(llm.seen) == 5)
        last_request = llm.seen[-1]
        contents = [r.content for m in last_request for r in m.tool_results]
        assert contents.count(OMITTED) == 2
        assert contents.count("page") == 2
        await agent.stop()

    run(scenario())


def test_agent_reports_rate_limit_as_an_error_message() -> None:
    async def scenario() -> None:
        agent, recorder = build_agent(RaisingLLM(), StubTools())
        await agent.on_user_text("hello")
        await wait_until(lambda: bool(recorder.of(Error)))
        assert "limit" in recorder.of(Error)[0].message
        await wait_until(lambda: states(recorder)[-1:] == ["idle"])
        await agent.stop()

    run(scenario())


def test_agent_pause_and_resume_adds_a_note() -> None:
    async def scenario() -> None:
        halted = ToolOutcome("paused", "paused by the user", outcome="paused", halt="pause")
        llm = ScriptedLLM(
            [tool_turn("c1"), tool_turn("c2"), Message(role="assistant", text="Finished.")]
        )
        tools = StubTools([halted])
        agent, recorder = build_agent(llm, tools)
        tools.before_first = agent.pause
        await agent.on_user_text("start")
        await wait_until(lambda: states(recorder)[-1:] == ["paused"])
        assert len(tools.calls) == 1
        await agent.resume()
        await wait_until(lambda: states(recorder)[-1:] == ["idle"] and len(tools.calls) == 2)
        notes = [m.text for m in agent.history if m.role == "user" and m.text]
        assert any("[the user paused you]" in text for text in notes)
        assert any("[the user pressed resume]" in text for text in notes)
        await agent.stop()

    run(scenario())


def test_resume_with_nothing_paused_does_nothing() -> None:
    async def scenario() -> None:
        llm = ScriptedLLM([])
        agent, recorder = build_agent(llm, StubTools())
        await agent.resume()
        assert recorder.messages == []
        assert llm.seen == []
        await agent.stop()

    run(scenario())


def test_pause_while_idle_reports_paused_and_resume_goes_back_to_idle() -> None:
    async def scenario() -> None:
        agent, recorder = build_agent(ScriptedLLM([]), StubTools())
        await agent.pause()
        assert states(recorder) == ["paused"]
        await agent.resume()
        assert states(recorder) == ["paused", "idle"]
        await agent.stop()

    run(scenario())


def test_a_later_message_reaches_the_model() -> None:
    async def scenario() -> None:
        llm = ScriptedLLM([tool_turn("c1"), Message(role="assistant", text="Okay.")])
        agent, recorder = build_agent(llm, StubTools())
        await agent.on_user_text("first")
        await wait_until(lambda: len(llm.seen) == 2 and states(recorder)[-1:] == ["idle"])
        await agent.on_user_text("actually second")
        await wait_until(lambda: len(llm.seen) >= 3 and states(recorder)[-1:] == ["idle"])
        sent = [m.text for m in llm.seen[-1] if m.role == "user" and m.text]
        assert any("actually second" in text for text in sent)
        await agent.stop()

    run(scenario())


def test_tool_result_dataclass_defaults() -> None:
    assert ToolResult("c1", "x").is_error is False
