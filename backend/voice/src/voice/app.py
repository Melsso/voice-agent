import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from contracts import DEFAULT_SESSION_ID
from fastapi import FastAPI, WebSocket
from redis.asyncio import Redis

from voice.config import settings
from voice.session import VoiceSession
from voice.speech.factory import create_stt, create_tts

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Loading speech models (first start downloads them)")
    app.state.stt, app.state.tts = await asyncio.gather(
        asyncio.to_thread(create_stt, settings),
        asyncio.to_thread(create_tts, settings),
    )
    app.state.redis = Redis.from_url(
        settings.redis_url,
        socket_timeout=settings.redis_socket_timeout,
        decode_responses=True
    )
    logger.info("Speech models ready")
    try:
        yield
    finally:
        await app.state.redis.aclose()


app = FastAPI(title="Voice Service", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws")
async def voice_websocket(
    websocket: WebSocket, session_id: str = DEFAULT_SESSION_ID
) -> None:
    state = websocket.app.state
    await VoiceSession(
        websocket,
        session_id=session_id,
        stt=state.stt,
        tts=state.tts,
        redis=state.redis,
        settings=settings,
    ).run()