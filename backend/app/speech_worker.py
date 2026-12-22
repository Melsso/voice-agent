import json
import os
import queue
import struct
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any, BinaryIO

import numpy as np

REQUEST = struct.Struct(">QI")
RESPONSE = struct.Struct(">QBI")
OK = 0
FAILED = 1
READY = 2

Job = tuple[int, bytes]
Handler = Callable[[bytes], bytes]


def _read_exact(stream: BinaryIO, size: int) -> bytes | None:
    data = stream.read(size)
    return data if len(data) == size else None


def _reader(stream: BinaryIO, jobs: queue.Queue[Job | None]) -> None:
    while True:
        header = _read_exact(stream, REQUEST.size)
        if header is None:
            break
        job_id, size = REQUEST.unpack(header)
        body = _read_exact(stream, size)
        if body is None:
            break
        jobs.put((job_id, body))
    jobs.put(None)


def _take(jobs: queue.Queue[Job | None], backlog: list[Job], shortest_first: bool) -> Job | None:
    if not backlog:
        first = jobs.get()
        if first is None:
            return None
        backlog.append(first)
    while True:
        try:
            item = jobs.get_nowait()
        except queue.Empty:
            break
        if item is None:
            return None
        backlog.append(item)
    if shortest_first:
        backlog.sort(key=lambda job: len(job[1]))
    return backlog.pop(0)


def _send(out: BinaryIO, job_id: int, status: int, payload: bytes) -> None:
    out.write(RESPONSE.pack(job_id, status, len(payload)) + payload)
    out.flush()


def _build_stt(config: dict[str, Any]) -> tuple[Handler, dict[str, Any]]:
    from faster_whisper import WhisperModel

    from app.speech import Speech

    model = WhisperModel(config["model"], device=config["device"], compute_type=config["compute"])
    segments, _ = model.transcribe(
        np.zeros(16000, dtype=np.float32), language="en", beam_size=1, vad_filter=False
    )
    list(segments)
    speech = Speech(model, None, 0)
    meta = {"device": config["device"], "compute": config["compute"]}
    return (lambda pcm: speech._transcribe(pcm).encode("utf-8")), meta


def _build_tts(config: dict[str, Any]) -> tuple[Handler, dict[str, Any]]:
    from piper import PiperVoice

    from app.speech import Speech

    voice = PiperVoice.load(config["voice"])
    rate = int(voice.config.sample_rate)
    speech = Speech(None, voice, rate)
    speech._synthesize("Ready.")
    return (lambda text: speech._synthesize(text.decode("utf-8"))), {"rate": rate}


def main() -> None:
    kind = sys.argv[1]
    config: dict[str, Any] = json.loads(sys.argv[2])
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    try:
        handler, meta = _build_stt(config) if kind == "stt" else _build_tts(config)
    except Exception as exc:
        traceback.print_exc()
        _send(out, 0, FAILED, str(exc)[:500].encode("utf-8"))
        raise SystemExit(1) from exc
    _send(out, 0, READY, json.dumps(meta).encode("utf-8"))

    jobs: queue.Queue[Job | None] = queue.Queue()
    threading.Thread(target=_reader, args=(sys.stdin.buffer, jobs), daemon=True).start()
    backlog: list[Job] = []
    while True:
        job = _take(jobs, backlog, kind == "stt")
        if job is None:
            break
        job_id, body = job
        started = time.monotonic()
        try:
            reply = handler(body)
        except Exception as exc:
            traceback.print_exc()
            _send(out, job_id, FAILED, str(exc)[:500].encode("utf-8"))
            continue
        _send(out, job_id, OK, reply)
        elapsed = time.monotonic() - started
        print(f"[{kind}] {len(body)} bytes in, {elapsed:.2f}s", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
