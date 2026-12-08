import asyncio
import contextlib
import json
import logging

from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    CancelRun,
    Command,
    PauseRun,
    ResumeRun,
    StartRun,
    events_stream,
    range_entries,
    read_entries,
    voice_control_adapter,
)
from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from api.config import settings

logger = logging.getLogger(__name__)

VOICE_MAX_SIZE = 8 * 1024 * 1024


class ClientSession:
    def __init__(self, websocket: WebSocket, redis: Redis) -> None:
        self._ws = websocket
        self._redis = redis
        self._session_id = settings.session_id
        self._voice: ClientConnection | None = None
        self._send_lock = asyncio.Lock()
        self._closed = False

    async def run(self) -> None:
        await self._ws.accept()
        await self._connect_voice()

        background = [asyncio.create_task(self._forward_events())]
        if self._voice is not None:
            background.append(asyncio.create_task(self._forward_voice(self._voice)))

        try:
            await self._receive_loop()
        finally:
            self._closed = True
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            if self._voice is not None:
                with contextlib.suppress(Exception):
                    await self._voice.close()

    async def _receive_loop(self) -> None:
        while True:
            message = await self._ws.receive()
            if message["type"] == "websocket.disconnect":
                return

            if message.get("bytes") is not None:
                await self._to_voice(message["bytes"])
            elif message.get("text") is not None:
                await self._handle_text(message["text"])

    async def _handle_text(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = None
        if not isinstance(data, dict):
            await self._send_error("Messages must be JSON objects")
            return

        kind = data.get("type")
        if kind == "start_run":
            text = str(data.get("text", "")).strip()
            if text:
                await self._push_command(
                    StartRun(session_id=self._session_id, text=text)
                )
        elif kind == "cancel_run":
            await self._push_command(CancelRun(session_id=self._session_id))
        elif kind == "pause_run":
            await self._push_command(PauseRun(session_id=self._session_id))
        elif kind == "resume_run":
            await self._push_command(ResumeRun(session_id=self._session_id))
        else:
            try:
                control = voice_control_adapter.validate_python(data)
            except ValidationError:
                await self._send_error(f"Unknown or invalid message: {kind}")
                return
            await self._to_voice(control.model_dump_json())

    async def _push_command(self, command: Command) -> None:
        try:
            await self._redis.xadd(
                COMMANDS_STREAM, {PAYLOAD_FIELD: command.model_dump_json()}
            )
        except RedisError:
            logger.exception("Failed to publish command")
            await self._send_error("Could not reach the message bus")

    async def _to_voice(self, data: str | bytes) -> None:
        voice = self._voice
        if voice is None:
            if isinstance(data, str):
                await self._send_json(
                    {"type": "voice_error", "message": "Voice service is not connected"}
                )
            return
        try:
            await voice.send(data)
        except WebSocketException:
            logger.info("Voice connection closed while sending")

    async def _connect_voice(self) -> None:
        url = f"{settings.voice_ws_url}?session_id={self._session_id}"
        try:
            self._voice = await connect(url, open_timeout=5, max_size=VOICE_MAX_SIZE)
        except (OSError, TimeoutError, WebSocketException):
            logger.warning("Voice service not reachable at %s", settings.voice_ws_url)
            await self._send_json(
                {"type": "voice_error", "message": "Voice service is not reachable"}
            )

    async def _forward_voice(self, voice: ClientConnection) -> None:
        try:
            async for message in voice:
                if isinstance(message, str):
                    await self._send_text(message)
                else:
                    await self._send_bytes(message)
        except WebSocketException:
            logger.info("Voice connection closed")
        finally:
            if self._voice is voice:
                self._voice = None
            if not self._closed:
                await self._send_json(
                    {"type": "voice_error", "message": "Voice connection lost"}
                )

    async def _replay(self, stream: str) -> str:
        while True:
            try:
                reply = await self._redis.xrevrange(stream, count=settings.replay_count)
                break
            except RedisError:
                logger.warning("Redis not ready, retrying")
                await asyncio.sleep(1)

        entries = range_entries(reply)
        entries.reverse()
        for _entry_id, fields in entries:
            payload = fields.get(PAYLOAD_FIELD)
            if payload:
                await self._send_text(payload)
        return entries[-1][0] if entries else "0-0"

    async def _forward_events(self) -> None:
        stream = events_stream(self._session_id)
        last_id = await self._replay(stream)

        while True:
            try:
                response = await self._redis.xread({stream: last_id}, count=100, block=5000)
            except RedisError:
                logger.exception("Event stream read failed")
                await asyncio.sleep(1)
                continue

            for entry_id, fields in read_entries(response):
                last_id = entry_id
                payload = fields.get(PAYLOAD_FIELD)
                if payload:
                    await self._send_text(payload)

    async def _send_text(self, text: str) -> None:
        async with self._send_lock:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_text(text)

    async def _send_bytes(self, data: bytes) -> None:
        async with self._send_lock:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_bytes(data)

    async def _send_json(self, payload: dict[str, str]) -> None:
        await self._send_text(json.dumps(payload))

    async def _send_error(self, message: str) -> None:
        await self._send_json({"type": "error", "message": message})