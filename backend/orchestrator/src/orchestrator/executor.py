import asyncio
import functools
import logging
from dataclasses import dataclass
from typing import Any

from contracts import (
    ErrorEvent,
    EventBase,
    RunFinished,
    RunStarted,
    RunState,
    RunStatus,
    StateChanged,
    TextDelta,
    ToolCalled,
    ToolResulted,
)

from orchestrator.config import Settings
from orchestrator.control import PauseReason, RunControl
from orchestrator.llm.base import (
    LLMProvider,
    Message,
    TextChunk,
    ToolCall,
    ToolResult,
    ToolSpec,
    TurnComplete,
)
from orchestrator.narration import NarrationRelay
from orchestrator.prompts import SYSTEM_PROMPT
from orchestrator.publisher import EventPublisher
from orchestrator.sessions import SessionHandle, SessionRegistry
from orchestrator.speech import SpeechSync

logger = logging.getLogger(__name__)

NOT_EXECUTED = "Not executed: the run was stopped before this tool ran."
RUN_ENDED_NOTE = "[The run ended before it completed.]"
TOOL_POLL_SECONDS = 1.0


@dataclass
class _Run:
    session_id: str
    run_id: str
    control: RunControl
    handle: SessionHandle
    pacing: bool = False


class Executor:
    def __init__(
        self,
        provider: LLMProvider,
        sessions: SessionRegistry,
        speech: SpeechSync,
        publisher: EventPublisher,
        settings: Settings,
    ) -> None:
        self._provider = provider
        self._sessions = sessions
        self._speech = speech
        self._publisher = publisher
        self._settings = settings

    async def pause(
        self,
        *,
        session_id: str,
        run_id: str,
        control: RunControl,
        reason: PauseReason = "user",
    ) -> None:
        if control.paused:
            if reason == "user" and control.pause_reason != "user":
                control.pause_reason = "user"
                await self._publisher.publish(
                    StateChanged(session_id=session_id, run_id=run_id, state=RunState.PAUSED)
                )
            return
        control.pause(reason)
        handle = self._sessions.peek(session_id)
        if handle is not None:
            await handle.runtime.pause()
        state = RunState.LISTENING if reason == "voice" else RunState.PAUSED
        await self._publisher.publish(
            StateChanged(session_id=session_id, run_id=run_id, state=state)
        )

    async def resume(self, *, session_id: str, run_id: str, control: RunControl) -> None:
        if not control.paused:
            return
        handle = self._sessions.peek(session_id)
        if handle is not None:
            info = await handle.runtime.resume()
            if info.changed:
                where = f" (now {info.url})" if info.url else ""
                control.add_note(
                    "[Note: while the run was paused, the active browser tab changed"
                    f"{where}. Check the page again before continuing.]"
                )
        control.resume()
        await self._publisher.publish(
            StateChanged(session_id=session_id, run_id=run_id, state=control.phase)
        )

    async def run(
        self,
        *,
        session_id: str,
        run_id: str,
        history: list[Message],
        text: str,
        control: RunControl,
    ) -> None:
        emit = functools.partial(self._emit, session_id, run_id)

        history.append(Message(role="user", text=text))
        status, detail = RunStatus.FAILED, None
        turn: Message | None = None
        results: list[ToolResult] = []
        handle: SessionHandle | None = None

        try:
            await emit(RunStarted, text=text)
            handle = await self._sessions.require(session_id)
            run = _Run(session_id, run_id, control, handle)
            run.pacing = self._settings.speech_pacing and await self._speech.available(session_id)
            await handle.runtime.reset(pacing=run.pacing)
            specs = await handle.tools.list_tools()

            steps = 0
            while True:
                if steps >= self._settings.max_steps:
                    status = RunStatus.MAX_STEPS
                    detail = f"Stopped after {self._settings.max_steps} steps."
                    break

                await self._gate(control)
                self._attach_note(history, control)
                await self._set_phase(run, emit, RunState.THINKING)

                turn = await self._think(history, specs, emit, control)
                if turn is None:
                    continue

                steps += 1
                results = []
                if turn.text:
                    control.remember(turn.text)
                    await self._speech.flush(session_id, run_id)

                if not turn.tool_calls:
                    if turn.text:
                        history.append(turn)
                    turn = None
                    status = RunStatus.COMPLETED
                    break

                for call in turn.tool_calls:
                    await self._gate(control)
                    await self._act(call, results, emit, run)

                self._commit(history, turn, results)
                turn = None

        except asyncio.CancelledError:
            status = RunStatus.CANCELLED
            raise
        except Exception as exc:
            logger.exception("Run %s failed", run_id)
            status, detail = RunStatus.FAILED, str(exc)
            await emit(ErrorEvent, message=detail)
        finally:
            if turn is not None:
                self._commit(history, turn, results)
            if history and history[-1].role == "user":
                history.append(Message(role="assistant", text=RUN_ENDED_NOTE))
            if handle is not None:
                await handle.runtime.reset(pacing=False)
            await emit(StateChanged, state=RunState.IDLE)
            await emit(RunFinished, status=status, message=detail)

    @staticmethod
    async def _gate(control: RunControl) -> None:
        if control.paused:
            await control.wait_resumed()

    @staticmethod
    def _attach_note(history: list[Message], control: RunControl) -> None:
        note, control.pending_note = control.pending_note, None
        if not note:
            return
        if history and history[-1].role == "user":
            last = history[-1]
            last.text = f"{last.text}\n{note}" if last.text else note
        else:
            history.append(Message(role="user", text=note))

    async def _set_phase(self, run: _Run, emit: Any, state: RunState) -> None:
        run.control.phase = state
        await emit(StateChanged, state=state)

    async def _think(
        self,
        history: list[Message],
        specs: list[ToolSpec],
        emit: Any,
        control: RunControl,
    ) -> Message | None:
        generation = asyncio.ensure_future(self._generate(history, specs, emit))
        paused = asyncio.ensure_future(control.pause_requested.wait())
        try:
            await asyncio.wait({generation, paused}, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            generation.cancel()
            paused.cancel()
            await asyncio.gather(generation, paused, return_exceptions=True)
            raise

        paused.cancel()
        if generation.done():
            return generation.result()

        generation.cancel()
        await asyncio.gather(generation, return_exceptions=True)
        return None

    async def _generate(
        self, history: list[Message], specs: list[ToolSpec], emit: Any
    ) -> Message:
        final: Message | None = None
        async for item in self._provider.stream(
            system=SYSTEM_PROMPT, messages=history, tools=specs
        ):
            if isinstance(item, TextChunk):
                await emit(TextDelta, text=item.text)
            elif isinstance(item, TurnComplete):
                final = item.message
        if final is None:
            raise RuntimeError("LLM stream ended without a final message")
        return final

    async def _act(
        self, call: ToolCall, results: list[ToolResult], emit: Any, run: _Run
    ) -> None:
        await self._set_phase(run, emit, RunState.ACTING)
        await emit(ToolCalled, call_id=call.id, name=call.name, arguments=call.arguments)

        relay = NarrationRelay(
            session_id=run.session_id,
            run_id=run.run_id,
            control=run.control,
            runtime=run.handle.runtime,
            speech=self._speech,
            publisher=self._publisher,
            pacing=run.pacing,
        )

        task = asyncio.ensure_future(
            run.handle.tools.call(call.name, call.arguments, relay.on_progress)
        )
        cancelled = False
        try:
            content, is_error = await self._await_tool(task, run.control)
        except asyncio.CancelledError:
            cancelled = True
            await run.handle.runtime.stop()
            content, is_error = await self._finish_in_flight(task)
        except TimeoutError:
            await run.handle.runtime.stop()
            task.cancel()
            content, is_error = "The tool timed out and was stopped.", True
        except Exception as exc:  # noqa: BLE001
            content, is_error = f"Tool call failed: {exc}", True
        finally:
            await relay.close(drain=not cancelled)

        results.append(ToolResult(call_id=call.id, content=content, is_error=is_error))
        await emit(
            ToolResulted,
            call_id=call.id,
            name=call.name,
            content=content,
            is_error=is_error,
        )
        if cancelled:
            raise asyncio.CancelledError

    async def _await_tool(
        self, task: "asyncio.Future[tuple[str, bool]]", control: RunControl
    ) -> tuple[str, bool]:
        active = 0.0
        while True:
            done, _pending = await asyncio.wait({task}, timeout=TOOL_POLL_SECONDS)
            if done:
                return task.result()
            if not control.paused:
                active += TOOL_POLL_SECONDS
            if active >= self._settings.tool_timeout_seconds:
                raise TimeoutError

    async def _finish_in_flight(
        self, task: "asyncio.Future[tuple[str, bool]]"
    ) -> tuple[str, bool]:
        try:
            return await asyncio.wait_for(task, timeout=self._settings.tool_grace_seconds)
        except Exception as exc:  # noqa: BLE001
            return f"Tool did not finish after the run was stopped: {exc!r}", True

    @staticmethod
    def _commit(history: list[Message], turn: Message, results: list[ToolResult]) -> None:
        done = {r.call_id for r in results}
        filled = list(results) + [
            ToolResult(call_id=c.id, content=NOT_EXECUTED, is_error=True)
            for c in turn.tool_calls
            if c.id not in done
        ]
        history.append(turn)
        history.append(Message(role="user", tool_results=filled))

    async def _emit(
        self,
        session_id: str,
        run_id: str,
        event_cls: type[EventBase],
        **fields: Any,
    ) -> None:
        await self._publisher.publish(
            event_cls(session_id=session_id, run_id=run_id, **fields)
        )