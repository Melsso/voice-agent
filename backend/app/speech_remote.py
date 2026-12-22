import asyncio
import contextlib
import itertools
import json
import logging
import platform
import sys
from typing import Any

from app.models import BACKEND_DIR, Settings
from app.speech_worker import FAILED, OK, READY, REQUEST, RESPONSE

logger = logging.getLogger("uvicorn.error")

START_TIMEOUT_S = 300.0


class WorkerError(RuntimeError):
    pass


class Worker:
    def __init__(self, kind: str, config: dict[str, Any]) -> None:
        self.kind = kind
        self._config = config
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[dict[str, Any]] | None = None
        self._pending: dict[int, asyncio.Future[bytes]] = {}
        self._ids = itertools.count(1)
        self._write_lock = asyncio.Lock()
        self._dead = False

    async def start(self) -> dict[str, Any]:
        self._proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "app.speech_worker",
            self.kind,
            json.dumps(self._config),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            cwd=BACKEND_DIR,
        )
        ready: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._ready = ready
        self._reader = asyncio.create_task(self._read())
        try:
            return await asyncio.wait_for(ready, START_TIMEOUT_S)
        except BaseException:
            await self.close()
            raise

    async def call(self, payload: bytes) -> bytes:
        proc = self._proc
        stdin = proc.stdin if proc is not None else None
        if proc is None or stdin is None or self._dead or proc.returncode is not None:
            raise WorkerError("the speech worker is not running")
        job_id = next(self._ids)
        future: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        self._pending[job_id] = future
        try:
            async with self._write_lock:
                stdin.write(REQUEST.pack(job_id, len(payload)) + payload)
                await stdin.drain()
            return await future
        finally:
            self._pending.pop(job_id, None)

    async def close(self) -> None:
        proc, self._proc = self._proc, None
        reader, self._reader = self._reader, None
        if proc is not None:
            if proc.stdin is not None:
                with contextlib.suppress(Exception):
                    proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 5.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if reader is not None:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    async def _read(self) -> None:
        proc = self._proc
        stream = proc.stdout if proc is not None else None
        if stream is None:
            return
        try:
            while True:
                header = await stream.readexactly(RESPONSE.size)
                job_id, status, size = RESPONSE.unpack(header)
                body = await stream.readexactly(size)
                self._deliver(job_id, status, body)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._fail_all("the speech worker exited")

    def _deliver(self, job_id: int, status: int, body: bytes) -> None:
        if job_id == 0:
            ready = self._ready
            if ready is None or ready.done():
                return
            if status == READY:
                ready.set_result(json.loads(body))
            else:
                ready.set_exception(WorkerError(body.decode("utf-8", errors="replace")))
            return
        future = self._pending.get(job_id)
        if future is None or future.done():
            return
        if status == OK:
            future.set_result(body)
        elif status == FAILED:
            future.set_exception(WorkerError(body.decode("utf-8", errors="replace")))

    def _fail_all(self, why: str) -> None:
        self._dead = True
        error = WorkerError(why)
        ready = self._ready
        if ready is not None and not ready.done():
            ready.set_exception(error)
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(error)


class RemoteSpeech:
    def __init__(self, stt: Worker, tts: Worker, rate: int) -> None:
        self._stt = stt
        self._tts = tts
        self.rate = rate

    async def transcribe(self, pcm: bytes) -> str:
        return (await self._stt.call(pcm)).decode("utf-8")

    async def synthesize(self, text: str) -> bytes:
        return await self._tts.call(text.encode("utf-8"))

    async def close(self) -> None:
        await asyncio.gather(self._stt.close(), self._tts.close(), return_exceptions=True)


def stt_candidates(settings: Settings) -> list[tuple[str, str]]:
    cpu = ("cpu", "int8")
    mps = [("mps", "float16"), ("mps", "float32")]
    if settings.stt_device == "cpu":
        return [cpu]
    if settings.stt_device == "mps":
        return mps
    return [*mps, cpu] if platform.system() == "Darwin" else [cpu]


async def _start_stt(settings: Settings) -> Worker:
    last: Exception | None = None
    for device, compute in stt_candidates(settings):
        worker = Worker(
            "stt", {"model": settings.stt_model, "device": device, "compute": compute}
        )
        try:
            meta = await worker.start()
        except Exception as exc:
            logger.warning("speech-to-text on %s/%s failed: %s", device, compute, exc)
            last = exc
            continue
        logger.info(
            "speech-to-text: %s on %s/%s", settings.stt_model, meta["device"], meta["compute"]
        )
        return worker
    raise RuntimeError(f"no speech-to-text backend could start: {last}")


async def load_speech(settings: Settings) -> RemoteSpeech | None:
    if settings.voice == "off":
        return None
    if not settings.tts_voice.is_file():
        raise FileNotFoundError(f"missing text-to-speech voice: {settings.tts_voice}")
    tts = Worker("tts", {"voice": str(settings.tts_voice)})
    stt_result, tts_result = await asyncio.gather(
        _start_stt(settings), tts.start(), return_exceptions=True
    )
    if isinstance(stt_result, Worker) and isinstance(tts_result, dict):
        return RemoteSpeech(stt_result, tts, int(tts_result["rate"]))
    if isinstance(stt_result, Worker):
        await stt_result.close()
    await tts.close()
    for result in (stt_result, tts_result):
        if isinstance(result, BaseException):
            raise result
    raise RuntimeError("the speech workers did not start")
