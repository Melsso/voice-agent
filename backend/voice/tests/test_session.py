import asyncio
from collections.abc import AsyncGenerator, Callable
from typing import Any, cast

from contracts import (
    PAYLOAD_FIELD,
    BarrierReached,
    EventBase,
    Narration,
    RunFinished,
    RunState,
    RunStatus,
    SpeechBarrier,
    StateChanged,
    TextDelta,
    speech_stream,
)

from voice.config import Settings
from voice.session import VoiceSession


class FakeWebSocket:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.chunks: list[bytes] = []

    async def send_text(self, text: str) -> None:
        self.texts.append(text)

    async def send_bytes(self, data: bytes) -> None:
        self.chunks.append(data)


class FakeRedis:
    def __init__(self) -> None:
        self.added: list[tuple[str, dict[str, str]]] = []

    async def xadd(
        self,
        stream: str,
        fields: dict[str, str],
        maxlen: int | None = None,
        approximate: bool | None = None,
    ) -> str:
        self.added.append((stream, fields))
        return "1-0"


class FakeTTS:
    sample_rate: int = 16_000

    async def synthesize(self, text: str) -> AsyncGenerator[bytes, None]:
        yield text.encode()


def make_session(ws: FakeWebSocket, redis: FakeRedis) -> VoiceSession:
    return VoiceSession(
        cast(Any, ws),
        session_id="s",
        stt=cast(Any, object()),
        tts=FakeTTS(),
        redis=cast(Any, redis),
        settings=Settings(),
    )


def fields(event: EventBase) -> dict[str, str]:
    return {PAYLOAD_FIELD: event.model_dump_json()}


def released_tokens(redis: FakeRedis) -> list[str]:
    return [
        BarrierReached.model_validate_json(entry[PAYLOAD_FIELD]).token
        for _stream, entry in redis.added
    ]


async def until(predicate: Callable[[], object], timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


async def stop(worker: asyncio.Task[None]) -> None:
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)


def test_narration_is_spoken_before_its_barrier_is_released() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        worker = asyncio.create_task(session._speech_worker())
        await session._on_event(fields(Narration(session_id="s", run_id="r1", text="Opening a new tab")))
        await session._on_event(fields(SpeechBarrier(session_id="s", run_id="r1", token="t1")))
        await until(lambda: redis.added)
        await stop(worker)

    asyncio.run(scenario())

    assert ws.chunks == [b"Opening a new tab"]
    assert redis.added[0][0] == speech_stream("s")
    assert released_tokens(redis) == ["t1"]


def test_stopping_speech_releases_pending_barriers_and_tells_the_browser() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_event(fields(Narration(session_id="s", run_id="r1", text="Opening a new tab")))
        await session._on_event(fields(SpeechBarrier(session_id="s", run_id="r1", token="t1")))
        await session._stop_speech()

    asyncio.run(scenario())

    assert released_tokens(redis) == ["t1"]
    assert any('"tts_stop"' in text for text in ws.texts)
    assert session._speech.empty()


def test_a_barrier_for_a_muted_run_is_answered_immediately() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_event(fields(Narration(session_id="s", run_id="r1", text="Opening a new tab")))
        await session._stop_speech()
        await session._on_event(fields(SpeechBarrier(session_id="s", run_id="r1", token="late")))

    asyncio.run(scenario())

    assert released_tokens(redis) == ["late"]
    assert session._speech.empty()


def test_pause_silences_speech_without_muting_the_run() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_event(fields(Narration(session_id="s", run_id="r1", text="First step")))
        assert session._speech.qsize() == 1

        await session._on_event(
            fields(StateChanged(session_id="s", run_id="r1", state=RunState.PAUSED))
        )
        assert session._speech.qsize() == 0

        await session._on_event(fields(Narration(session_id="s", run_id="r1", text="Second step")))
        assert session._speech.qsize() == 1

    asyncio.run(scenario())


def test_a_cancelled_run_stays_muted() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_event(fields(Narration(session_id="s", run_id="r1", text="Starting now")))
        await session._on_event(
            fields(RunFinished(session_id="s", run_id="r1", status=RunStatus.CANCELLED))
        )
        assert session._speech.qsize() == 0

        await session._on_event(
            fields(
                TextDelta(
                    session_id="s",
                    run_id="r1",
                    text="This sentence is long enough to be spoken. More",
                )
            )
        )
        assert session._speech.qsize() == 0

    asyncio.run(scenario())


def test_text_is_spoken_sentence_by_sentence_and_the_tail_when_the_run_ends() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_event(
            fields(
                TextDelta(
                    session_id="s",
                    run_id="r1",
                    text="This sentence is long enough to be spoken. And a start",
                )
            )
        )
        assert session._speech.qsize() == 1
        assert session._speech.get_nowait().text == "This sentence is long enough to be spoken."

        await session._on_event(
            fields(RunFinished(session_id="s", run_id="r1", status=RunStatus.COMPLETED))
        )
        assert session._speech.get_nowait().text == "And a start"

    asyncio.run(scenario())