import logging

from contracts import PAYLOAD_FIELD, EventBase, events_stream
from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class EventPublisher:
    def __init__(self, redis: Redis, maxlen: int = 10_000) -> None:
        self._redis = redis
        self._maxlen = maxlen

    async def publish(self, event: EventBase) -> None:
        try:
            await self._redis.xadd(
                events_stream(event.session_id),
                {PAYLOAD_FIELD: event.model_dump_json()},
                maxlen=self._maxlen,
                approximate=True,
            )
        except Exception:
            logger.exception("Failed to publish event %s", getattr(event, "type", "?"))