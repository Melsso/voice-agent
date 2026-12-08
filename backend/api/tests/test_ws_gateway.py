import asyncio
import json
from typing import Any, cast

from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    CancelRun,
    PauseRun,
    ResumeRun,
    StartRun,
    command_adapter,
)

from api.ws_gateway import ClientSession


class FakeWebSocket:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def send_text(self, text: str) -> None:
        self.texts.append(text)


class FakeRedis:
    def __init__(self, history: list[tuple[str, dict[str, str]]] | None = None) -> None:
        self.added: list[tuple[str, dict[str, str]]] = []
        self.history = history or []

    async def xadd(self, stream: str, fields: dict[str, str]) -> str:
        self.added.append((stream, fields))
        return "1-0"

    async def xrevrange(self, stream: str, count: int) -> list[tuple[str, dict[str, str]]]:
        return self.history[:count]


def make_session(redis: FakeRedis, ws: FakeWebSocket | None = None) -> ClientSession:
    return ClientSession(cast(Any, ws or FakeWebSocket()), cast(Any, redis))


def sent_commands(redis: FakeRedis) -> list[Any]:
    return [
        command_adapter.validate_json(fields[PAYLOAD_FIELD])
        for stream, fields in redis.added
        if stream == COMMANDS_STREAM
    ]


def test_browser_messages_become_commands() -> None:
    redis = FakeRedis()
    session = make_session(redis)

    async def scenario() -> None:
        await session._handle_text(json.dumps({"type": "start_run", "text": "  open example.com "}))
        await session._handle_text(json.dumps({"type": "pause_run"}))
        await session._handle_text(json.dumps({"type": "resume_run"}))
        await session._handle_text(json.dumps({"type": "cancel_run"}))

    asyncio.run(scenario())

    commands = sent_commands(redis)
    assert [type(c) for c in commands] == [StartRun, PauseRun, ResumeRun, CancelRun]
    assert commands[0].text == "open example.com"


def test_a_blank_start_run_is_ignored() -> None:
    redis = FakeRedis()
    session = make_session(redis)

    asyncio.run(session._handle_text(json.dumps({"type": "start_run", "text": "   "})))

    assert redis.added == []


def test_unknown_and_malformed_messages_get_an_error_back() -> None:
    redis, ws = FakeRedis(), FakeWebSocket()
    session = make_session(redis, ws)

    async def scenario() -> None:
        await session._handle_text(json.dumps({"type": "launch_missiles"}))
        await session._handle_text("[1, 2]")

    asyncio.run(scenario())

    assert redis.added == []
    assert [json.loads(text)["type"] for text in ws.texts] == ["error", "error"]


def test_replay_sends_oldest_first_and_returns_the_last_id() -> None:
    history = [("2-0", {PAYLOAD_FIELD: "second"}), ("1-0", {PAYLOAD_FIELD: "first"})]
    redis, ws = FakeRedis(history), FakeWebSocket()
    session = make_session(redis, ws)

    last_id = asyncio.run(session._replay("events:default"))

    assert ws.texts == ["first", "second"]
    assert last_id == "2-0"


def test_replay_of_an_empty_stream_starts_from_the_beginning() -> None:
    redis, ws = FakeRedis(), FakeWebSocket()
    session = make_session(redis, ws)

    assert asyncio.run(session._replay("events:default")) == "0-0"
    assert ws.texts == []