import asyncio
import functools
import logging
from typing import Any

from contracts import (
    ErrorEvent,
    EventBase,
    RunFinished,
    RunState,
    RunStatus,
    StateChanged,
    TextDelta,
    ToolCalled,
    ToolResulted,
)

from orchestrator.config import Settings
from orchestrator.llm.base import (
    LLMProvider,
    Message,
    TextChunk,
    ToolCall,
    ToolResult,
    ToolSpec,
    TurnComplete,
)
from orchestrator.mcp_client import ToolClient
from orchestrator.prompts import SYSTEM_PROMPT
from orchestrator.publisher import EventPublisher

logger = logging.getLogger(__name__)

NOT_EXECUTED = "Not executed: the run was stopped before this tool ran."
RUN_ENDED_NOTE = "[The run ended before it completed.]"


class Executor:
    def __init__(
        self,
        provider: LLMProvider,
        tools: ToolClient,
        publisher: EventPublisher,
        settings: Settings,
    ) -> None:
        self._provider = provider
        self._tools = tools
        self._publisher = publisher
        self._settings = settings

    async def run(
        self,
        *,
        session_id: str,
        run_id: str,
        history: list[Message],
        text: str,
    ) -> None:
        emit = functools.partial(self._emit, session_id, run_id)

        history.append(Message(role="user", text=text))
        status, detail = RunStatus.FAILED, None
        turn: Message | None = None
        results: list[ToolResult] = []

        try:
            specs = await self._tools.list_tools()

            for _ in range(self._settings.max_steps):
                await emit(StateChanged, state=RunState.THINKING)
                turn = await self._think(history, specs, emit)
                results = []

                if not turn.tool_calls:
                    if turn.text:
                        history.append(turn)
                    turn = None
                    status = RunStatus.COMPLETED
                    break

                for call in turn.tool_calls:
                    await self._act(call, results, emit)

                self._commit(history, turn, results)
                turn = None
            else:
                status = RunStatus.MAX_STEPS
                detail = f"Stopped after {self._settings.max_steps} steps."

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
            await emit(StateChanged, state=RunState.IDLE)
            await emit(RunFinished, status=status, message=detail)

    async def _think(self, history: list[Message], specs: list[ToolSpec], emit: Any) -> Message:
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

    async def _act(self, call: ToolCall, results: list[ToolResult], emit: Any) -> None:
        await emit(StateChanged, state=RunState.ACTING)
        await emit(ToolCalled, call_id=call.id, name=call.name, arguments=call.arguments)

        task = asyncio.ensure_future(self._tools.call(call.name, call.arguments))
        cancelled = False
        try:
            content, is_error = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
            content, is_error = await self._finish_in_flight(task)
        except (TimeoutError, RuntimeError, ConnectionError, OSError) as exc:
            logger.exception("Tool call failed: %s", call.name)
            content, is_error = f"Tool call failed: {exc}", True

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

    async def _finish_in_flight(self, task: "asyncio.Future[tuple[str, bool]]") -> tuple[str, bool]:
        try:
            return await asyncio.wait_for(task, timeout=self._settings.tool_grace_seconds)
        except TimeoutError:
            logger.warning("Tool did not finish within the grace period")
            return "Tool did not finish after the run was stopped.", True
        except (RuntimeError, ConnectionError, OSError) as exc:
            logger.exception("Tool failed while finishing after cancellation")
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