import asyncio
import logging
import time

from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    CancelRun,
    ErrorEvent,
    PauseRun,
    ResumeRun,
    StartRun,
    command_adapter,
    read_entries,
)
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from orchestrator.control import RunControl
from orchestrator.executor import Executor
from orchestrator.history import HistoryStore
from orchestrator.llm.base import Message
from orchestrator.publisher import EventPublisher

logger = logging.getLogger(__name__)


class OrchestratorService:
    def __init__(
        self,
        redis: Redis,
        executor: Executor,
        store: HistoryStore,
        publisher: EventPublisher,
    ) -> None:
        self._redis = redis
        self._executor = executor
        self._store = store
        self._publisher = publisher
        self._runs: dict[str, asyncio.Task[None]] = {}
        self._controls: dict[str, RunControl] = {}
        self._run_ids: dict[str, str] = {}
        self._histories: dict[str, list[Message]] = {}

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
        tasks = [t for t in self._runs.values() if not t.done()]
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
        elif isinstance(command, CancelRun):
            self._cancel(command.session_id)
        elif isinstance(command, PauseRun):
            await self._pause(command.session_id)
        elif isinstance(command, ResumeRun):
            await self._resume(command.session_id)

    def _active(self, session_id: str) -> tuple[RunControl, str] | None:
        task = self._runs.get(session_id)
        control = self._controls.get(session_id)
        run_id = self._run_ids.get(session_id)
        if task is None or task.done() or control is None or run_id is None:
            return None
        return control, run_id

    async def _history(self, session_id: str) -> list[Message]:
        if session_id not in self._histories:
            self._histories[session_id] = await self._store.load(session_id)
        return self._histories[session_id]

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

        history = await self._history(command.session_id)
        control = RunControl()
        self._controls[command.session_id] = control
        self._run_ids[command.session_id] = command.run_id
        self._runs[command.session_id] = asyncio.create_task(
            self._run(command, history, control)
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

    def _cancel(self, session_id: str) -> None:
        task = self._runs.get(session_id)
        if task is not None and not task.done():
            task.cancel()

    async def _pause(self, session_id: str) -> None:
        active = self._active(session_id)
        if active is not None:
            control, run_id = active
            await self._executor.pause(
                session_id=session_id, run_id=run_id, control=control
            )

    async def _resume(self, session_id: str) -> None:
        active = self._active(session_id)
        if active is not None:
            control, run_id = active
            await self._executor.resume(
                session_id=session_id, run_id=run_id, control=control
            )