import asyncio
import logging

from browser_runtime.server import mcp, runtime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def serve() -> None:
    try:
        async with runtime.lock:
            await runtime.ensure()
    except Exception:
        logger.warning("Browser not reachable yet, will connect on demand", exc_info=True)

    try:
        await mcp.run_streamable_http_async()
    finally:
        await runtime.close()


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()