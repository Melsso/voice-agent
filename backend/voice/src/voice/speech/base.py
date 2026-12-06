from collections.abc import AsyncIterator
from typing import Protocol


class SpeechToText(Protocol):
    async def transcribe(self, pcm16: bytes, sample_rate: int) -> str:
        """Transcribe mono PCM16 audio and return the text (empty if none)."""
        ...


class TextToSpeech(Protocol):
    sample_rate: int

    def synthesize(self, text: str) -> AsyncIterator[bytes]:
        """Yield mono PCM16 audio at `sample_rate` for one sentence."""
        ...