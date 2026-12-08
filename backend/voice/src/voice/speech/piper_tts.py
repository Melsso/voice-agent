import asyncio
import threading
from collections.abc import AsyncGenerator
from pathlib import Path

from piper import PiperVoice


class PiperTTS:
    def __init__(self, model_path: Path) -> None:
        self._voice = PiperVoice.load(str(model_path))
        self.sample_rate: int = self._voice.config.sample_rate
        self._lock = threading.Lock()

    async def synthesize(self, text: str) -> AsyncGenerator[bytes, None]:
        for chunk in await asyncio.to_thread(self._render, text):
            yield chunk

    def _render(self, text: str) -> list[bytes]:
        with self._lock:
            return [chunk.audio_int16_bytes for chunk in self._voice.synthesize(text)]