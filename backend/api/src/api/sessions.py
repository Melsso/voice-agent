import asyncio
import logging
from enum import IntEnum

from contracts import (
    LEASE_SECONDS,
    RECORD_TTL_SECONDS,
    SESSION_ID_FIELD,
    SESSION_REQUESTS_STREAM,
    STARTING_TTL_SECONDS,
    SessionInfo,
    session_alive_key,
    session_key,
    session_owner_key,
)
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

POLL_SECONDS = 0.5
REQUEST_RESEND_SECONDS = 3.0


class SessionUnavailable(Exception):
    pass


class Beat(IntEnum):
    TAKEN = 0
    OK = 1
    LAPSED = 2


_HEARTBEAT = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('EXPIRE', KEYS[1], ARGV[2])
if ARGV[3] == '1' then
  if not redis.call('SET', KEYS[2], '1', 'EX', ARGV[2], 'XX') then return 2 end
  redis.call('EXPIRE', KEYS[3], ARGV[4])
end
return 1
"""

_RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""


class SessionDirectory:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._heartbeat = redis.register_script(_HEARTBEAT)
        self._release = redis.register_script(_RELEASE)

    async def get(self, session_id: str) -> SessionInfo | None:
        try:
            raw = await self._redis.get(session_key(session_id))
        except RedisError:
            logger.exception("Could not read the session record")
            return None
        if not raw:
            return None
        try:
            return SessionInfo.model_validate_json(raw)
        except ValidationError:
            return None

    async def get_ready(self, session_id: str) -> SessionInfo | None:
        info = await self.get(session_id)
        return info if info is not None and info.ready else None

    async def claim_owner(self, session_id: str, token: str) -> bool:
        return await self._set_owner(session_id, token, nx=True)

    async def take_over(self, session_id: str, token: str) -> None:
        await self._set_owner(session_id, token, nx=False)

    async def release_owner(self, session_id: str, token: str) -> None:
        try:
            await self._release(keys=[session_owner_key(session_id)], args=[token])
        except RedisError:
            logger.warning("Could not release the session owner key")

    async def _set_owner(self, session_id: str, token: str, *, nx: bool) -> bool:
        try:
            result = await self._redis.set(
                session_owner_key(session_id), token, nx=nx, ex=LEASE_SECONDS
            )
        except RedisError as exc:
            raise SessionUnavailable("Could not reach the session store.") from exc
        return bool(result)

    async def heartbeat(self, session_id: str, token: str, *, renew: bool) -> Beat:
        try:
            result = await self._heartbeat(
                keys=[
                    session_owner_key(session_id),
                    session_alive_key(session_id),
                    session_key(session_id),
                ],
                args=[token, LEASE_SECONDS, int(renew), RECORD_TTL_SECONDS],
            )
        except RedisError:
            logger.warning("Heartbeat failed, will retry")
            return Beat.OK
        return Beat(int(result))

    async def attach(self, session_id: str, token: str) -> SessionInfo:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + STARTING_TTL_SECONDS
        next_request = 0.0

        while loop.time() < deadline:
            info = await self.get(session_id)

            if info is not None and info.ready:
                if await self.heartbeat(session_id, token, renew=True) is Beat.OK:
                    return info
            elif info is not None and info.state == "failed":
                raise SessionUnavailable(info.error or "The browser session failed to start.")

            starting = info is not None and info.state == "starting"
            if not starting and loop.time() >= next_request:
                await self._request(session_id)
                next_request = loop.time() + REQUEST_RESEND_SECONDS

            await asyncio.sleep(POLL_SECONDS)

        raise SessionUnavailable("Timed out waiting for a browser session.")

    async def _request(self, session_id: str) -> None:
        try:
            await self._redis.xadd(
                SESSION_REQUESTS_STREAM,
                {SESSION_ID_FIELD: session_id},
                maxlen=1000,
                approximate=True,
            )
        except RedisError as exc:
            raise SessionUnavailable("Could not reach the message bus.") from exc