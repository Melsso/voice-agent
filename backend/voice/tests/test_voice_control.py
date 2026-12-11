import asyncio
from collections.abc import AsyncGenerator, Callable
from typing import Any, cast

from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    PauseRun,
    SpeechEnd,
    SpeechStart,
    UserInput,
    command_adapter,
)

from voice.config import Settings
from voice.session import VoiceSession


class FakeWebSocket:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def send_text(self, text: str) -> None:
        self.texts.append(text)

    async def send_bytes(self, data: bytes) -> None:
        return None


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


class FakeSTT:
    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, pcm16: bytes, sample_rate: int) -> str:
        return self.text


def make_session(
    ws: FakeWebSocket, redis: FakeRedis, transcript: str = "open example.com"
) -> VoiceSession:
    return VoiceSession(
        cast(Any, ws),
        session_id="s",
        stt=cast(Any, FakeSTT(transcript)),
        tts=FakeTTS(),
        redis=cast(Any, redis),
        settings=Settings(),
    )


def commands(redis: FakeRedis) -> list[Any]:
    return [
        command_adapter.validate_json(fields[PAYLOAD_FIELD])
        for stream, fields in redis.added
        if stream == COMMANDS_STREAM
    ]


async def until(predicate: Callable[[], object], timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def test_speech_start_silences_playback_and_holds_the_run() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    asyncio.run(session._on_control(SpeechStart().model_dump_json()))

    sent = commands(redis)
    assert len(sent) == 1
    assert isinstance(sent[0], PauseRun) and sent[0].reason == "voice"
    assert any('"tts_stop"' in text for text in ws.texts)


def test_a_too_short_utterance_still_releases_the_hold() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_control(SpeechStart().model_dump_json())
        await session._on_control(SpeechEnd().model_dump_json())

    asyncio.run(scenario())

    last = commands(redis)[-1]
    assert isinstance(last, UserInput) and last.text == "" and last.source == "voice"


def test_a_finished_utterance_is_transcribed_and_submitted() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis)

    async def scenario() -> None:
        await session._on_control(SpeechStart().model_dump_json())
        session._on_audio(bytes(16_000))
        await session._on_control(SpeechEnd().model_dump_json())
        await until(lambda: any(isinstance(c, UserInput) for c in commands(redis)))

    asyncio.run(scenario())

    submitted = [c for c in commands(redis) if isinstance(c, UserInput)]
    assert submitted[0].text == "open example.com"


def test_phantom_transcripts_are_submitted_as_empty() -> None:
    ws, redis = FakeWebSocket(), FakeRedis()
    session = make_session(ws, redis, transcript="Thank you.")

    async def scenario() -> None:
        await session._on_control(SpeechStart().model_dump_json())
        session._on_audio(bytes(16_000))
        await session._on_control(SpeechEnd().model_dump_json())
        await until(lambda: any(isinstance(c, UserInput) for c in commands(redis)))

    asyncio.run(scenario())

    submitted = [c for c in commands(redis) if isinstance(c, UserInput)]
    assert submitted[0].text == ""