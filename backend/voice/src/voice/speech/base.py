from collections.abc import AsyncGenerator
from typing import Protocol


class SpeechToText(Protocol):
    async def transcribe(self, pcm16: bytes, sample_rate: int) -> str: ...


class TextToSpeech(Protocol):
    sample_rate: int

    def synthesize(self, text: str) -> AsyncGenerator[bytes, None]: ...