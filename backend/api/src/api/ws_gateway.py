import asyncio
import contextlib
import json
import logging
import uuid

from contracts import (
    COMMANDS_STREAM,
    HEARTBEAT_SECONDS,
    PAYLOAD_FIELD,
    CancelRun,
    Command,
    PauseRun,
    ResumeRun,
    UserInput,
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
from api.sessions import Beat, SessionDirectory, SessionUnavailable

logger = logging.getLogger(__name__)

VOICE_MAX_SIZE = 8 * 1024 * 1024

CLOSE_NORMAL = 1000
CLOSE_EXPIRED = 4001
CLOSE_VOICE_LOST = 4002


def _is_take_over(raw: str) -> bool:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and data.get("type") == "take_over"


class ClientSession:
    def __init__(
        self,
        websocket: WebSocket,
        redis: Redis,
        directory: SessionDirectory,
        session_id: str,
    ) -> None:
        self._ws = websocket
        self._redis = redis
        self._directory = directory
        self._session_id = session_id
        self._token = uuid.uuid4().hex
        self._voice: ClientConnection | None = None
        self._send_lock = asyncio.Lock()
        self._attached = False
        self._closed = False

    async def run(self) -> None:
        await self._ws.accept()
        try:
            owned = await self._acquire()
        except SessionUnavailable as exc:
            await self._send_status("unavailable", str(exc))
            await self._close(1011)
            return
        if not owned:
            return
        try:
            await self._serve()
        finally:
            self._closed = True
            await self._directory.release_owner(self._session_id, self._token)

    async def _acquire(self) -> bool:
        if await self._directory.claim_owner(self._session_id, self._token):
            return True

        await self._send_status("busy")
        while True:
            message = await self._ws.receive()
            if message["type"] == "websocket.disconnect":
                return False
            text = message.get("text")
            if text is not None and _is_take_over(text):
                # The previous owner notices on its next heartbeat and closes itself.
                await self._directory.take_over(self._session_id, self._token)
                return True

    async def _serve(self) -> None:
        if not await self._connect_voice():
            await self._close(CLOSE_VOICE_LOST)
            return
        voice = self._voice
        assert voice is not None

        background = [
            asyncio.create_task(self._forward_events()),
            asyncio.create_task(self._prepare_session()),
            asyncio.create_task(self._heartbeat()),
            asyncio.create_task(self._forward_voice(voice)),
        ]

        try:
            await self._receive_loop()
        finally:
            self._closed = True
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            with contextlib.suppress(Exception):
                await voice.close()

    async def _prepare_session(self) -> None:
        await self._send_status("starting")
        try:
            await self._directory.attach(self._session_id, self._token)
        except SessionUnavailable as exc:
            await self._send_status("unavailable", str(exc))
            return
        self._attached = True
        await self._send_status("ready")

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            beat = await self._directory.heartbeat(
                self._session_id, self._token, renew=self._attached
            )
            if beat is Beat.TAKEN:
                await self._send_status("taken")
                await self._close(CLOSE_NORMAL)
                return
            if beat is Beat.LAPSED:
                await self._send_status("unavailable", "The browser session expired.")
                await self._close(CLOSE_EXPIRED)
                return

    async def _receive_loop(self) -> None:
        while True:
            try:
                message = await self._ws.receive()
            except (RuntimeError, WebSocketDisconnect):
                return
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
        if kind == "user_input":
            text = str(data.get("text", "")).strip()
            if text:
                await self._push_command(
                    UserInput(session_id=self._session_id, text=text, source="text")
                )
        elif kind == "cancel_run":
            await self._push_command(CancelRun(session_id=self._session_id))
        elif kind == "pause_run":
            await self._push_command(PauseRun(session_id=self._session_id))
        elif kind == "resume_run":
            await self._push_command(ResumeRun(session_id=self._session_id))
        elif kind == "take_over":
            return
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

    async def _connect_voice(self) -> bool:
        url = f"{settings.voice_ws_url}?session_id={self._session_id}"
        try:
            self._voice = await connect(url, open_timeout=5, max_size=VOICE_MAX_SIZE)
        except (OSError, TimeoutError, WebSocketException):
            logger.warning("Voice service not reachable at %s", settings.voice_ws_url)
            await self._send_json(
                {"type": "voice_error", "message": "Voice service is not reachable"}
            )
            return False
        return True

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
                await self._close(CLOSE_VOICE_LOST)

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

    async def _close(self, code: int) -> None:
        with contextlib.suppress(Exception):
            await self._ws.close(code=code)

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

    async def _send_status(self, status: str, message: str = "") -> None:
        payload = {"type": "session_status", "status": status}
        if message:
            payload["message"] = message
        await self._send_json(payload)