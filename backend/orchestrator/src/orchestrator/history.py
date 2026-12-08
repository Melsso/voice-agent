import json
import logging
from dataclasses import asdict
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from orchestrator.llm.base import Message, ToolCall, ToolResult

logger = logging.getLogger(__name__)

KEEP_FULL_MESSAGES = 8
OLD_RESULT_LIMIT = 600


def _key(session_id: str) -> str:
    return f"history:{session_id}"


def _is_start(message: Message) -> bool:
    return message.role == "user" and not message.tool_results


def compact(history: list[Message], max_messages: int) -> None:
    for message in history[: max(0, len(history) - KEEP_FULL_MESSAGES)]:
        message.tool_results = [
            r
            if len(r.content) <= OLD_RESULT_LIMIT
            else ToolResult(
                call_id=r.call_id,
                content=r.content[:OLD_RESULT_LIMIT] + " ...[older output trimmed]",
                is_error=r.is_error,
            )
            for r in message.tool_results
        ]

    while len(history) > max_messages:
        history.pop(0)
    while history and not _is_start(history[0]):
        history.pop(0)


def _from_dict(data: dict[str, Any]) -> Message:
    return Message(
        role=data["role"],
        text=data.get("text", ""),
        tool_calls=[ToolCall(**c) for c in data.get("tool_calls", [])],
        tool_results=[ToolResult(**r) for r in data.get("tool_results", [])],
    )


class HistoryStore:
    def __init__(self, redis: Redis, max_messages: int) -> None:
        self._redis = redis
        self._max_messages = max_messages

    async def load(self, session_id: str) -> list[Message]:
        try:
            raw = await self._redis.get(_key(session_id))
        except RedisError:
            logger.exception("Could not load history")
            return []
        if not raw:
            return []
        try:
            history = [_from_dict(item) for item in json.loads(raw)]
        except (ValueError, KeyError, TypeError):
            logger.exception("Stored history is unreadable, starting fresh")
            return []
        compact(history, self._max_messages)
        return history

    async def save(self, session_id: str, history: list[Message]) -> None:
        compact(history, self._max_messages)
        try:
            await self._redis.set(
                _key(session_id), json.dumps([asdict(m) for m in history])
            )
        except RedisError:
            logger.exception("Could not save history")