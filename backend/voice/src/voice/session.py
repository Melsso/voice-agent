import asyncio
import contextlib
import logging

from contracts import (
    COMMANDS_STREAM,
    INPUT_SAMPLE_RATE,
    PAYLOAD_FIELD,
    PlaybackStop,
    PttEnd,
    PttStart,
    RunFinished,
    RunStatus,
    Speak,
    StartRun,
    TextDelta,
    Transcript,
    TtsFormat,
    TtsStop,
    VoiceError,
    event_adapter,
    events_stream,
    voice_control_adapter,
)
from fastapi import WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from voice.config import Settings
from voice.sentences import SentenceChunker, split_sentences
from voice.speech.base import SpeechToText, TextToSpeech

logger = logging.getLogger(__name__)

BYTES_PER_SECOND = INPUT_SAMPLE_RATE * 2  # mono PCM16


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
        self._speech: asyncio.Queue[tuple[int, str]] = asyncio.Queue()
        self._chunker = SentenceChunker()
        self._run_id: str | None = None
        self._muted_run: str | None = None

    async def run(self) -> None:
        await self._ws.accept()
        await self._send_model(TtsFormat(sample_rate=self._tts.sample_rate))

        workers = [
            asyncio.create_task(self._speech_worker()),
            asyncio.create_task(self._consume_events()),
        ]
        try:
            await self._receive_loop()
        finally:
            everything = [*workers, *self._tasks]
            for task in everything:
                task.cancel()
            await asyncio.gather(*everything, return_exceptions=True)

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
            case PttStart():
                self._stop_speech()
                self._audio = bytearray()
            case PttEnd():
                await self._finish_ptt()
            case PlaybackStop():
                self._stop_speech()
            case Speak(text=text):
                self._stop_speech()
                for sentence in split_sentences(text):
                    self._enqueue(sentence)

    async def _finish_ptt(self) -> None:
        audio, self._audio = self._audio, None
        if audio is None:
            return

        duration_ms = len(audio) / BYTES_PER_SECOND * 1000
        if duration_ms < self._settings.min_audio_ms:
            await self._send_model(Transcript(text=""))
            return

        self._spawn(self._transcribe(bytes(audio)))

    async def _transcribe(self, audio: bytes) -> None:
        try:
            text = await self._stt.transcribe(audio, INPUT_SAMPLE_RATE)
        except Exception:
            logger.exception("Transcription failed")
            await self._send_model(VoiceError(message="Transcription failed"))
            await self._send_model(Transcript(text=""))
            return

        await self._send_model(Transcript(text=text))

        if text and self._settings.submit_transcripts:
            command = StartRun(session_id=self._session_id, text=text)
            try:
                await self._redis.xadd(
                    COMMANDS_STREAM, {PAYLOAD_FIELD: command.model_dump_json()}
                )
            except RedisError:
                logger.exception("Failed to submit transcript")
                await self._send_model(VoiceError(message="Could not reach the message bus"))

    async def _latest_id(self, stream: str) -> str:
        while True:
            try:
                entries = await self._redis.xrevrange(stream, count=1)
                return entries[0][0] if entries else "0-0"
            except RedisError:
                logger.warning("Redis not ready, retrying")
                await asyncio.sleep(1)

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

            for _stream, entries in response or []:
                for entry_id, fields in entries:
                    last_id = entry_id
                    await self._on_event(fields)

    async def _on_event(self, fields: dict[str, str]) -> None:
        try:
            event = event_adapter.validate_json(fields[PAYLOAD_FIELD])
        except (KeyError, ValidationError):
            return

        if isinstance(event, TextDelta):
            if event.run_id != self._run_id:
                self._run_id = event.run_id
                self._chunker = SentenceChunker()
            if event.run_id == self._muted_run:
                return
            for sentence in self._chunker.feed(event.text):
                self._enqueue(sentence)

        elif isinstance(event, RunFinished) and event.run_id == self._run_id:
            if event.status == RunStatus.CANCELLED:
                self._stop_speech()
                await self._send_model(TtsStop())
            elif event.run_id != self._muted_run:
                tail = self._chunker.flush()
                if tail:
                    self._enqueue(tail)
            self._chunker = SentenceChunker()

    def _enqueue(self, sentence: str) -> None:
        self._speech.put_nowait((self._epoch, sentence))

    def _stop_speech(self) -> None:
        self._epoch += 1
        self._muted_run = self._run_id
        while not self._speech.empty():
            self._speech.get_nowait()

    async def _speech_worker(self) -> None:
        while True:
            epoch, text = await self._speech.get()
            if epoch != self._epoch:
                continue
            try:
                async with contextlib.aclosing(self._tts.synthesize(text)) as chunks:
                    async for chunk in chunks:
                        if epoch != self._epoch:
                            break
                        await self._send_bytes(chunk)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Speech synthesis failed")
                await self._send_model(VoiceError(message="Speech synthesis failed"))

    def _spawn(self, coro: "asyncio.Future[None] | object") -> None:
        task = asyncio.ensure_future(coro)  # type: ignore[arg-type]
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send_model(self, model: BaseModel) -> None:
        async with self._send_lock:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_text(model.model_dump_json())

    async def _send_bytes(self, data: bytes) -> None:
        async with self._send_lock:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_bytes(data)