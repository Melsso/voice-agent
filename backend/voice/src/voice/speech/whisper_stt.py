import asyncio
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

EXPECTED_SAMPLE_RATE = 16_000


class WhisperSTT:
    def __init__(
        self,
        model: str,
        language: str | None,
        device: str,
        compute_type: str,
        download_root: Path,
        workers: int,
        cpu_threads: int,
    ) -> None:
        self._model = WhisperModel(
            model,
            device=device,
            compute_type=compute_type,
            download_root=str(download_root),
            num_workers=workers,
            cpu_threads=cpu_threads,
        )
        self._language = language
        self._slots = asyncio.Semaphore(workers)

    async def transcribe(self, pcm16: bytes, sample_rate: int) -> str:
        if sample_rate != EXPECTED_SAMPLE_RATE:
            raise ValueError(f"Expected {EXPECTED_SAMPLE_RATE} Hz audio, got {sample_rate}")
        async with self._slots:
            return await asyncio.to_thread(self._run, pcm16)

    def _run(self, pcm16: bytes) -> str:
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _info = self._model.transcribe(
            audio,
            language=self._language,
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()