import asyncio
import contextlib
import logging
import time
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any

from contracts import (
    COMMANDS_STREAM,
    INPUT_SAMPLE_RATE,
    PAYLOAD_FIELD,
    BarrierReached,
    Narration,
    PauseRun,
    PlaybackStop,
    RunFinished,
    RunStarted,
    RunState,
    RunStatus,
    Speak,
    SpeechBarrier,
    SpeechEnd,
    SpeechStart,
    StateChanged,
    TextDelta,
    Transcript,
    TtsFormat,
    TtsStop,
    UserInput,
    VoiceError,
    event_adapter,
    events_stream,
    range_entries,
    read_entries,
    speech_stream,
    voice_control_adapter,
    voice_presence_key,
)
from fastapi import WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from voice.config import Settings
from voice.filters import clean_transcript
from voice.sentences import SentenceChunker, split_sentences
from voice.speech.base import SpeechToText, TextToSpeech

logger = logging.getLogger(__name__)

BYTES_PER_SECOND = INPUT_SAMPLE_RATE * 2  # mono PCM16
PRESENCE_TTL_SECONDS = 10
PRESENCE_INTERVAL_SECONDS = 3


@dataclass(frozen=True)
class SpeechItem:
    epoch: int
    text: str | None = None
    token: str | None = None


class VoiceSession:
    def __init__(
        self,
        websocket: WebSocket,
        *,
        session_id: str,
        stt: SpeechToText,
        tts: TextToSpeech,
        redis: Redis,
        settings: Settings,
    ) -> None:
        self._ws = websocket
        self._session_id = session_id
        self._stt = stt
        self._tts = tts
        self._redis = redis
        self._settings = settings

        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()

        self._audio: bytearray | None = None

        self._epoch = 0
        self._speech: asyncio.Queue[SpeechItem] = asyncio.Queue()
        self._chunker = SentenceChunker()
        self._run_id: str | None = None
        self._muted_run: str | None = None
        self._playback_end = 0.0

    async def run(self) -> None:
        await self._ws.accept()
        await self._send_model(TtsFormat(sample_rate=self._tts.sample_rate))

        workers = [
            asyncio.create_task(self._speech_worker()),
            asyncio.create_task(self._consume_events()),
            asyncio.create_task(self._presence()),
        ]
        try:
            await self._receive_loop()
        finally:
            everything = [*workers, *self._tasks]
            for task in everything:
                task.cancel()
            await asyncio.gather(*everything, return_exceptions=True)
            with contextlib.suppress(RedisError):
                await self._redis.delete(voice_presence_key(self._session_id))

    async def _presence(self) -> None:
        key = voice_presence_key(self._session_id)
        while True:
            try:
                await self._redis.set(key, "1", ex=PRESENCE_TTL_SECONDS)
            except RedisError:
                logger.warning("Could not refresh voice presence")
            await asyncio.sleep(PRESENCE_INTERVAL_SECONDS)

    async def _receive_loop(self) -> None:
        while True:
            message = await self._ws.receive()
            if message["type"] == "websocket.disconnect":
                return

            if message.get("bytes") is not None:
                self._on_audio(message["bytes"])
            elif message.get("text") is not None:
                await self._on_control(message["text"])

    def _on_audio(self, data: bytes) -> None:
        if self._audio is None:
            return
        if len(self._audio) < self._settings.max_audio_seconds * BYTES_PER_SECOND:
            self._audio.extend(data)

    async def _on_control(self, raw: str) -> None:
        try:
            control = voice_control_adapter.validate_json(raw)
        except ValidationError:
            await self._send_model(VoiceError(message="Invalid voice control message"))
            return

        match control:
            case SpeechStart():
                await self._stop_speech(mute=False)
                self._audio = bytearray()
                await self._publish(PauseRun(session_id=self._session_id, reason="voice"))
            case SpeechEnd():
                await self._finish_speech()
            case PlaybackStop():
                await self._stop_speech()
            case Speak(text=text):
                await self._stop_speech()
                for sentence in split_sentences(text):
                    self._enqueue_text(sentence)

    async def _publish(self, command: PauseRun | UserInput) -> bool:
        try:
            await self._redis.xadd(
                COMMANDS_STREAM, {PAYLOAD_FIELD: command.model_dump_json()}
            )
        except RedisError:
            logger.exception("Failed to publish command")
            await self._send_model(VoiceError(message="Could not reach the message bus"))
            return False
        return True

    async def _finish_speech(self) -> None:
        audio, self._audio = self._audio, None
        if audio is None:
            return

        duration_ms = len(audio) / BYTES_PER_SECOND * 1000
        if duration_ms < self._settings.min_audio_ms:
            await self._submit("")
            return

        self._spawn(self._transcribe(bytes(audio)))

    async def _transcribe(self, audio: bytes) -> None:
        text = ""
        try:
            text = clean_transcript(await self._stt.transcribe(audio, INPUT_SAMPLE_RATE))
        except Exception:
            logger.exception("Transcription failed")
            await self._send_model(VoiceError(message="Transcription failed"))
        await self._submit(text)

    async def _submit(self, text: str) -> None:
        submitted = False
        if self._settings.submit_transcripts:
            submitted = await self._publish(
                UserInput(session_id=self._session_id, text=text, source="voice")
            )
        await self._send_model(Transcript(text=text, submitted=submitted))

    async def _latest_id(self, stream: str) -> str:
        while True:
            try:
                entries = range_entries(await self._redis.xrevrange(stream, count=1))
            except RedisError:
                logger.warning("Redis not ready, retrying")
                await asyncio.sleep(1)
                continue
            return entries[0][0] if entries else "0-0"

    async def _consume_events(self) -> None:
        stream = events_stream(self._session_id)
        last_id = await self._latest_id(stream)

        while True:
            try:
                response = await self._redis.xread({stream: last_id}, count=100, block=5000)
            except RedisError:
                logger.exception("Event stream read failed")
                await asyncio.sleep(1)
                continue

            for entry_id, fields in read_entries(response):
                last_id = entry_id
                await self._on_event(fields)

    async def _on_event(self, fields: dict[str, str]) -> None:
        try:
            event = event_adapter.validate_json(fields[PAYLOAD_FIELD])
        except (KeyError, ValidationError):
            return

        if (
            isinstance(event, (RunStarted, TextDelta, Narration, SpeechBarrier))
            and event.run_id
            and event.run_id != self._run_id
        ):
            self._run_id = event.run_id
            self._chunker = SentenceChunker()

        muted = event.run_id is not None and event.run_id == self._muted_run

        if isinstance(event, TextDelta):
            if muted:
                return
            for sentence in self._chunker.feed(event.text):
                self._enqueue_text(sentence)

        elif isinstance(event, Narration):
            if not muted:
                self._enqueue_text(event.text)

        elif isinstance(event, SpeechBarrier):
            if muted:
                await self._release(event.token)
                return
            tail = self._chunker.flush()
            if tail:
                self._enqueue_text(tail)
            self._speech.put_nowait(SpeechItem(self._epoch, token=event.token))

        elif isinstance(event, StateChanged) and event.state in (
            RunState.PAUSED,
            RunState.LISTENING,
        ):
            self._chunker = SentenceChunker()
            await self._stop_speech(mute=False)

        elif isinstance(event, RunFinished) and event.run_id == self._run_id:
            if event.status == RunStatus.CANCELLED:
                await self._stop_speech()
            elif not muted:
                tail = self._chunker.flush()
                if tail:
                    self._enqueue_text(tail)
            self._chunker = SentenceChunker()

    def _enqueue_text(self, text: str) -> None:
        self._speech.put_nowait(SpeechItem(self._epoch, text=text))

    async def _stop_speech(self, *, mute: bool = True) -> None:
        self._epoch += 1
        self._playback_end = 0.0
        if mute:
            self._muted_run = self._run_id

        pending: list[str] = []
        while not self._speech.empty():
            item = self._speech.get_nowait()
            if item.token:
                pending.append(item.token)
        for token in pending:
            await self._release(token)

        await self._send_model(TtsStop())

    async def _release(self, token: str) -> None:
        reply = BarrierReached(token=token)
        try:
            await self._redis.xadd(
                speech_stream(self._session_id),
                {PAYLOAD_FIELD: reply.model_dump_json()},
                maxlen=1000,
                approximate=True,
            )
        except RedisError:
            logger.exception("Could not publish barrier reply")

    async def _wait_playback(self, epoch: int) -> None:
        while epoch == self._epoch:
            remaining = self._playback_end - time.monotonic()
            if remaining <= 0:
                return
            await asyncio.sleep(min(remaining, 0.1))

    async def _speech_worker(self) -> None:
        while True:
            item = await self._speech.get()

            if item.epoch != self._epoch:
                if item.token:
                    await self._release(item.token)
                continue

            if item.token:
                await self._wait_playback(item.epoch)
                await self._release(item.token)
                continue

            if not item.text:
                continue

            try:
                async with contextlib.aclosing(self._tts.synthesize(item.text)) as chunks:
                    async for chunk in chunks:
                        if item.epoch != self._epoch:
                            break
                        await self._send_audio(chunk)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Speech synthesis failed")
                await self._send_model(VoiceError(message="Speech synthesis failed"))

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send_model(self, model: BaseModel) -> None:
        async with self._send_lock:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_text(model.model_dump_json())

    async def _send_audio(self, chunk: bytes) -> None:
        async with self._send_lock:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_bytes(chunk)
        now = time.monotonic()
        self._playback_end = max(now, self._playback_end) + len(chunk) / (
            2 * self._tts.sample_rate
        )