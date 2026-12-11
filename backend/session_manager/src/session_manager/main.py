import asyncio
import logging

from redis.asyncio import Redis

from session_manager.config import settings
from session_manager.docker_ops import DockerOps
from session_manager.manager import SessionManager


async def serve() -> None:
    redis = Redis.from_url(
        settings.redis_url,
        socket_timeout=settings.redis_socket_timeout,
        decode_responses=True,
    )
    try:
        await SessionManager(settings, DockerOps(settings), redis).run()
    finally:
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