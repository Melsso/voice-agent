import logging
from dataclasses import dataclass

from contracts import SessionInfo, session_key
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from orchestrator.mcp_client import ToolClient
from orchestrator.runtime_control import RuntimeControl

logger = logging.getLogger(__name__)


class SessionUnavailable(Exception):
    pass


@dataclass
class SessionHandle:
    session_id: str
    generation: str
    tools: ToolClient
    runtime: RuntimeControl

    async def close(self) -> None:
        await self.tools.close()
        await self.runtime.close()


class SessionRegistry:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._handles: dict[str, SessionHandle] = {}

    def peek(self, session_id: str) -> SessionHandle | None:
        return self._handles.get(session_id)

    async def require(self, session_id: str) -> SessionHandle:
        try:
            raw = await self._redis.get(session_key(session_id))
        except RedisError as exc:
            raise SessionUnavailable("Could not look up the browser session.") from exc
        if not raw:
            raise SessionUnavailable("The browser session is not running.")
        try:
            info = SessionInfo.model_validate_json(raw)
        except ValidationError as exc:
            raise SessionUnavailable("The browser session record is invalid.") from exc
        if not info.ready:
            raise SessionUnavailable(f"The browser session is {info.state}.")

        handle = self._handles.get(session_id)
        if handle is not None and handle.generation == info.generation:
            return handle
        if handle is not None:
            await handle.close()

        handle = SessionHandle(
            session_id=session_id,
            generation=info.generation,
            tools=ToolClient(info.runtime_url),
            runtime=RuntimeControl(info.runtime_url),
        )
        self._handles[session_id] = handle
        return handle

    async def close_all(self) -> None:
        handles, self._handles = list(self._handles.values()), {}
        for handle in handles:
            await handle.close()