import asyncio
import logging
import time
from typing import cast

from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    CancelRun,
    ErrorEvent,
    StartRun,
    command_adapter,
)
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from orchestrator.executor import Executor
from orchestrator.llm.base import Message
from orchestrator.publisher import EventPublisher

StreamResponse = list[
    tuple[
        str,
        list[tuple[str, dict[str, str]]],
    ]
]
logger = logging.getLogger(__name__)


class OrchestratorService:
    def __init__(self, redis: Redis, executor: Executor, publisher: EventPublisher) -> None:
        self._redis = redis
        self._executor = executor
        self._publisher = publisher
        self._runs: dict[str, asyncio.Task[None]] = {}
        self._histories: dict[str, list[Message]] = {}

    async def serve(self) -> None:
        last_id = f"{int(time.time() * 1000)}-0"
        logger.info("Listening for commands")

        while True:
            try:
                response = cast(
                    StreamResponse,
                    await self._redis.xread({COMMANDS_STREAM: last_id}, count=10, block=5000)
                )
            except RedisError:
                logger.warning("Command stream read failed, retrying", exc_info=True)
                await asyncio.sleep(1)
                continue

            for _stream, entries in response or []:
                for entry_id, fields in entries:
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

    async def _start(self, command: StartRun) -> None:
        running = self._runs.get(command.session_id)
        if running is not None and not running.done():
            await self._publisher.publish(
                ErrorEvent(
                    session_id=command.session_id,
                    run_id=command.run_id,
                    message="A run is already in progress. Cancel it first.",
                )
            )
            return

        history = self._histories.setdefault(command.session_id, [])
        self._runs[command.session_id] = asyncio.create_task(
            self._executor.run(
                session_id=command.session_id,
                run_id=command.run_id,
                history=history,
                text=command.text,
            )
        )

    def _cancel(self, session_id: str) -> None:
        task = self._runs.get(session_id)
        if task is not None and not task.done():
            task.cancel()