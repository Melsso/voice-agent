import asyncio
import base64
import logging
import re
from collections.abc import Coroutine
from typing import Any, Protocol

import numpy as np

from app.models import Emit, ServerMessage, Speak, SpeakStop

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
MAX_PENDING_CLIPS = 4
PHANTOMS = frozenset(
    {
        "thank you",
        "thanks",
        "thanks for watching",
        "thank you for watching",
        "you",
        "bye",
        "uh",
        "um",
        "hmm",
    }
)

_NOISE_TAGS = re.compile(r"[\[(][^\])]*[\])]")


def normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split())


def clean_transcript(text: str) -> str:
    return " ".join(_NOISE_TAGS.sub(" ", text).split())


def is_speech(text: str) -> bool:
    heard = normalize(text)
    return bool(heard) and heard not in PHANTOMS


class Speech:
    def __init__(self, transcriber: Any, voice: Any, voice_rate: int) -> None:
        self._transcriber = transcriber
        self._voice = voice
        self.rate = voice_rate
        self._stt_lock = asyncio.Lock()
        self._tts_lock = asyncio.Lock()

    def warm(self) -> None:
        self._transcribe(bytes(SAMPLE_RATE * BYTES_PER_SAMPLE))
        self._synthesize("Ready.")

    async def transcribe(self, pcm: bytes) -> str:
        async with self._stt_lock:
            return await asyncio.to_thread(self._transcribe, pcm)

    async def synthesize(self, text: str) -> bytes:
        async with self._tts_lock:
            return await asyncio.to_thread(self._synthesize, text)

    def _transcribe(self, pcm: bytes) -> str:
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _ = self._transcriber.transcribe(
            samples,
            language="en",
            beam_size=1,
            temperature=0.0,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return clean_transcript(" ".join(segment.text.strip() for segment in segments))

    def _synthesize(self, text: str) -> bytes:
        return b"".join(chunk.audio_int16_bytes for chunk in self._voice.synthesize(text))


class SpeechEngine(Protocol):
    rate: int

    async def transcribe(self, pcm: bytes) -> str: ...

    async def synthesize(self, text: str) -> bytes: ...


class Listener(Protocol):
    async def on_user_text(self, text: str) -> None: ...

    def speech_failed(self) -> None: ...


class VoiceChannel:
    def __init__(self, speech: SpeechEngine, listener: Listener, send: Emit) -> None:
        self._speech = speech
        self._listener = listener
        self._send = send
        self._playing: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    async def emit(self, message: ServerMessage) -> None:
        if isinstance(message, SpeakStop):
            self._playing.clear()
        elif isinstance(message, Speak):
            voiced = await self._with_audio(message)
            if voiced is None:
                return
            message = voiced
        await self._send(message)

    async def feed(self, pcm: bytes) -> None:
        if len(self._tasks) >= MAX_PENDING_CLIPS:
            self._listener.speech_failed()
            return
        self._spawn(self._transcribe(pcm))

    def speak_done(self, speak_id: str) -> None:
        self._playing.discard(speak_id)

    async def close(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _with_audio(self, message: Speak) -> Speak | None:
        self._playing.add(message.id)
        try:
            pcm = await self._speech.synthesize(message.text)
        except Exception:
            logger.exception("text-to-speech failed")
            return message
        if message.id not in self._playing:
            return None
        encoded = base64.b64encode(pcm).decode("ascii")
        return Speak(id=message.id, text=message.text, audio=encoded, rate=self._speech.rate)

    async def _transcribe(self, pcm: bytes) -> None:
        try:
            text = await self._speech.transcribe(pcm)
        except Exception:
            logger.exception("speech recognition failed")
            text = ""
        if not is_speech(text):
            self._listener.speech_failed()
            return
        await self._listener.on_user_text(text)

    def _spawn(self, coroutine: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
