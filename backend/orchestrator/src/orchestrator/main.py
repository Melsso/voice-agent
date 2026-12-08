import asyncio
import logging

from redis.asyncio import Redis

from orchestrator.config import Settings
from orchestrator.executor import Executor
from orchestrator.history import HistoryStore
from orchestrator.llm.factory import create_provider
from orchestrator.mcp_client import ToolClient
from orchestrator.publisher import EventPublisher
from orchestrator.runtime_control import RuntimeControl
from orchestrator.service import OrchestratorService
from orchestrator.speech import SpeechSync

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = Settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    tools = ToolClient(settings.mcp_url)
    runtime = RuntimeControl(settings.mcp_url)
    publisher = EventPublisher(redis)
    speech = SpeechSync(redis, publisher, settings.speech_wait_seconds)
    store = HistoryStore(redis, settings.history_max_messages)
    executor = Executor(create_provider(settings), tools, runtime, speech, publisher, settings)
    service = OrchestratorService(redis, executor, store, publisher)

    logger.info("LLM provider: %s", settings.llm_provider)

    try:
        try:
            await tools.start()
        except Exception:
            logger.warning("MCP runtime not reachable yet, will connect on first run", exc_info=True)
        await service.serve()
    finally:
        await service.shutdown()
        await tools.close()
        await runtime.close()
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