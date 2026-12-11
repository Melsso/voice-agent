import asyncio
import logging

from redis.asyncio import Redis

from orchestrator.config import Settings
from orchestrator.executor import Executor
from orchestrator.history import HistoryStore
from orchestrator.interpreter import Interpreter
from orchestrator.llm.factory import create_provider
from orchestrator.publisher import EventPublisher
from orchestrator.service import OrchestratorService
from orchestrator.sessions import SessionRegistry
from orchestrator.speech import SpeechSync

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = Settings()
    redis = Redis.from_url(
        settings.redis_url,
        socket_timeout=settings.redis_socket_timeout,
        decode_responses=True,
    )
    provider = create_provider(settings)
    sessions = SessionRegistry(redis)
    publisher = EventPublisher(redis)
    speech = SpeechSync(redis, publisher, settings.speech_wait_seconds)
    store = HistoryStore(redis, settings.history_max_messages)
    executor = Executor(provider, sessions, speech, publisher, settings)
    service = OrchestratorService(redis, executor, store, publisher, Interpreter(provider))

    logger.info("LLM provider: %s", settings.llm_provider)

    try:
        await service.serve()
    finally:
        await service.shutdown()
        await sessions.close_all()
        await redis.aclose()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()