import asyncio
import logging
import uuid

from contracts import (
    PAYLOAD_FIELD,
    BarrierReached,
    SpeechBarrier,
    range_entries,
    read_entries,
    speech_stream,
    voice_presence_key,
)
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from orchestrator.publisher import EventPublisher

logger = logging.getLogger(__name__)


class SpeechSync:
    def __init__(self, redis: Redis, publisher: EventPublisher, wait_seconds: float) -> None:
        self._redis = redis
        self._publisher = publisher
        self._wait_seconds = wait_seconds

    async def available(self, session_id: str) -> bool:
        try:
            return bool(await self._redis.exists(voice_presence_key(session_id)))
        except RedisError:
            return False

    async def flush(self, session_id: str, run_id: str) -> None:
        await self._publisher.publish(
            SpeechBarrier(session_id=session_id, run_id=run_id, token=uuid.uuid4().hex)
        )

    async def wait_idle(self, session_id: str, run_id: str) -> bool:
        token = uuid.uuid4().hex
        stream = speech_stream(session_id)

        try:
            entries = range_entries(await self._redis.xrevrange(stream, count=1))
        except RedisError:
            return False
        last_id = entries[0][0] if entries else "0-0"

        await self._publisher.publish(
            SpeechBarrier(session_id=session_id, run_id=run_id, token=token)
        )

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._wait_seconds
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                logger.warning("Timed out waiting for speech to finish")
                return False
            try:
                response = await self._redis.xread(
                    {stream: last_id}, count=50, block=max(1, int(min(remaining, 1.0) * 1000))
                )
            except RedisError:
                return False

            for entry_id, fields in read_entries(response):
                last_id = entry_id
                try:
                    reply = BarrierReached.model_validate_json(fields[PAYLOAD_FIELD])
                except (KeyError, ValidationError):
                    continue
                if reply.token == token:
                    return True