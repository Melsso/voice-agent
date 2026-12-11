import asyncio
import logging
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import Any

from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    CancelRun,
    ErrorEvent,
    Narration,
    PauseRun,
    ResumeRun,
    StartRun,
    UserInput,
    UserMessage,
    command_adapter,
    read_entries,
)
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from orchestrator.control import PauseReason, RunControl
from orchestrator.executor import Executor
from orchestrator.history import HistoryStore
from orchestrator.interpreter import Intent, Interpreter
from orchestrator.llm.base import Message
from orchestrator.publisher import EventPublisher

logger = logging.getLogger(__name__)

ACKNOWLEDGEMENTS: dict[str, str] = {
    "amend": "Got it.",
    "cancel": "Okay, cancelled.",
    "pause": "Okay, paused.",
    "resume": "Okay, continuing.",
}


@dataclass
class _ActiveRun:
    run_id: str
    goal: str
    control: RunControl
    task: asyncio.Task[None]
    gate: asyncio.Lock = field(default_factory=asyncio.Lock)


def _is_task(text: str, source: str) -> bool:
    if source == "text":
        return bool(text)
    return len(text) >= 3 and any(c.isalpha() for c in text)


class OrchestratorService:
    def __init__(
        self,
        redis: Redis,
        executor: Executor,
        store: HistoryStore,
        publisher: EventPublisher,
        interpreter: Interpreter,
    ) -> None:
        self._redis = redis
        self._executor = executor
        self._store = store
        self._publisher = publisher
        self._interpreter = interpreter
        self._runs: dict[str, _ActiveRun] = {}
        self._background: set[asyncio.Task[None]] = set()

    async def serve(self) -> None:
        last_id = f"{int(time.time() * 1000)}-0"
        logger.info("Listening for commands")

        while True:
            try:
                response = await self._redis.xread(
                    {COMMANDS_STREAM: last_id}, count=10, block=5000
                )
            except RedisError:
                logger.warning("Command stream read failed, retrying", exc_info=True)
                await asyncio.sleep(1)
                continue

            for entry_id, fields in read_entries(response):
                last_id = entry_id
                try:
                    await self._dispatch(fields)
                except Exception:
                    logger.exception("Failed to handle command %s", entry_id)

    async def shutdown(self) -> None:
        tasks = [run.task for run in self._runs.values() if not run.task.done()]
        tasks += [t for t in self._background if not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _dispatch(self, fields: dict[str, str]) -> None:
        try:
            command = command_adapter.validate_json(fields[PAYLOAD_FIELD])
        except (KeyError, ValidationError):
            logger.warning("Ignoring malformed command: %r", fields)
            return

        if isinstance(command, StartRun):
            await self._start(command)
        elif isinstance(command, UserInput):
            await self._user_input(command)
        elif isinstance(command, CancelRun):
            self._cancel(command.session_id)
        elif isinstance(command, PauseRun):
            await self._pause(command.session_id, command.reason)
        elif isinstance(command, ResumeRun):
            await self._resume(command.session_id)

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _active(self, session_id: str) -> _ActiveRun | None:
        run = self._runs.get(session_id)
        return None if run is None or run.task.done() else run

    async def _start(self, command: StartRun) -> None:
        if self._active(command.session_id) is not None:
            await self._publisher.publish(
                ErrorEvent(
                    session_id=command.session_id,
                    run_id=command.run_id,
                    message="A run is already in progress. Stop it first.",
                )
            )
            return

        history = await self._store.load(command.session_id)
        control = RunControl()
        task = asyncio.create_task(self._run(command, history, control))
        self._runs[command.session_id] = _ActiveRun(
            command.run_id, command.text, control, task
        )

    async def _run(
        self, command: StartRun, history: list[Message], control: RunControl
    ) -> None:
        try:
            await self._executor.run(
                session_id=command.session_id,
                run_id=command.run_id,
                history=history,
                text=command.text,
                control=control,
            )
        finally:
            await self._store.save(command.session_id, history)
            current = self._runs.get(command.session_id)
            if current is not None and current.run_id == command.run_id:
                del self._runs[command.session_id]

    async def _user_input(self, command: UserInput) -> None:
        text = command.text.strip()
        run = self._active(command.session_id)

        if run is None:
            if _is_task(text, command.source):
                await self._start(
                    StartRun(session_id=command.session_id, run_id=command.run_id, text=text)
                )
            return

        if not text:
            self._spawn(self._release_hold(command.session_id, run))
            return

        await self._publisher.publish(
            UserMessage(session_id=command.session_id, run_id=run.run_id, text=text)
        )
        self._spawn(self._interpret(command.session_id, run, text))

    @staticmethod
    def _state_of(control: RunControl) -> str:
        if not control.paused:
            return "running"
        return "paused_by_user" if control.pause_reason == "user" else "paused_by_voice"

    async def _release_hold(self, session_id: str, run: _ActiveRun) -> None:
        async with run.gate:
            if run.control.paused and run.control.pause_reason == "voice":
                await self._resume(session_id)

    async def _interpret(self, session_id: str, run: _ActiveRun, text: str) -> None:
        async with run.gate:
            intent = await self._interpreter.interpret(
                goal=run.goal,
                state=self._state_of(run.control),
                spoken=list(run.control.spoken),
                text=text,
            )
            if run.task.done():
                if intent == "amend":
                    await self._start(StartRun(session_id=session_id, text=text))
                return
            await self._apply(session_id, run, intent, text)

    async def _apply(
        self, session_id: str, run: _ActiveRun, intent: Intent, text: str
    ) -> None:
        control = run.control
        if intent == "amend":
            control.add_note(f"[The user said: {text}]")
            await self._resume(session_id)
        elif intent == "cancel":
            run.task.cancel()
            await asyncio.gather(run.task, return_exceptions=True)
        elif intent == "pause":
            await self._executor.pause(
                session_id=session_id, run_id=run.run_id, control=control, reason="user"
            )
        elif intent == "resume":
            await self._resume(session_id)
        else:
            if control.paused and control.pause_reason == "voice":
                await self._resume(session_id)
            return

        await self._acknowledge(session_id, intent)

    async def _acknowledge(self, session_id: str, intent: str) -> None:
        await self._publisher.publish(
            Narration(session_id=session_id, run_id=None, text=ACKNOWLEDGEMENTS[intent])
        )

    def _cancel(self, session_id: str) -> None:
        run = self._active(session_id)
        if run is not None:
            run.task.cancel()

    async def _pause(self, session_id: str, reason: PauseReason = "user") -> None:
        run = self._active(session_id)
        if run is not None:
            await self._executor.pause(
                session_id=session_id, run_id=run.run_id, control=run.control, reason=reason
            )

    async def _resume(self, session_id: str) -> None:
        run = self._active(session_id)
        if run is not None:
            await self._executor.resume(
                session_id=session_id, run_id=run.run_id, control=run.control
            )