import asyncio
import json
from collections.abc import Callable
from typing import Any, cast

import pytest
from contracts import (
    COMMANDS_STREAM,
    PAYLOAD_FIELD,
    CancelRun,
    PauseRun,
    ResumeRun,
    UserInput,
    command_adapter,
)

from api.sessions import Beat
from api.ws_gateway import ClientSession

SESSION_ID = "a" * 32


class FakeWebSocket:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.closed: list[int] = []

    async def send_text(self, text: str) -> None:
        self.texts.append(text)

    async def close(self, code: int = 1000) -> None:
        self.closed.append(code)


class FakeRedis:
    def __init__(self, history: list[tuple[str, dict[str, str]]] | None = None) -> None:
        self.added: list[tuple[str, dict[str, str]]] = []
        self.history = history or []

    async def xadd(self, stream: str, fields: dict[str, str]) -> str:
        self.added.append((stream, fields))
        return "1-0"

    async def xrevrange(self, stream: str, count: int) -> list[tuple[str, dict[str, str]]]:
        return self.history[:count]


class FakeDirectory:
    def __init__(self, beats: list[Beat] | None = None) -> None:
        self.beats = list(beats or [])
        self.renewed: list[bool] = []
        self.after_first: Callable[[], None] | None = None

    async def heartbeat(self, session_id: str, token: str, *, renew: bool) -> Beat:
        self.renewed.append(renew)
        beat = self.beats.pop(0)
        if len(self.renewed) == 1 and self.after_first is not None:
            self.after_first()
        return beat


def make_session(
    redis: FakeRedis,
    ws: FakeWebSocket | None = None,
    directory: FakeDirectory | None = None,
) -> ClientSession:
    return ClientSession(
        cast(Any, ws or FakeWebSocket()),
        cast(Any, redis),
        cast(Any, directory or FakeDirectory()),
        SESSION_ID,
    )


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
        await session._handle_text(json.dumps({"type": "user_input", "text": "  open example.com "}))
        await session._handle_text(json.dumps({"type": "pause_run"}))
        await session._handle_text(json.dumps({"type": "resume_run"}))
        await session._handle_text(json.dumps({"type": "cancel_run"}))

    asyncio.run(scenario())

    commands = sent_commands(redis)
    assert [type(c) for c in commands] == [UserInput, PauseRun, ResumeRun, CancelRun]
    assert commands[0].text == "open example.com"
    assert commands[0].source == "text"
    assert commands[1].reason == "user"


def test_blank_user_input_is_ignored() -> None:
    redis = FakeRedis()
    session = make_session(redis)

    asyncio.run(session._handle_text(json.dumps({"type": "user_input", "text": "   "})))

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


def test_a_heartbeat_that_finds_a_new_owner_closes_the_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("api.ws_gateway.HEARTBEAT_SECONDS", 0)
    ws = FakeWebSocket()
    session = make_session(FakeRedis(), ws, FakeDirectory([Beat.TAKEN]))

    asyncio.run(session._heartbeat())

    assert json.loads(ws.texts[-1]) == {"type": "session_status", "status": "taken"}
    assert ws.closed == [1000]


def test_a_lapsed_lease_tells_the_client_and_closes_with_the_expired_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("api.ws_gateway.HEARTBEAT_SECONDS", 0)
    ws = FakeWebSocket()
    session = make_session(FakeRedis(), ws, FakeDirectory([Beat.LAPSED]))

    asyncio.run(session._heartbeat())

    assert json.loads(ws.texts[-1])["status"] == "unavailable"
    assert ws.closed == [4001]


def test_the_lease_is_only_renewed_once_the_session_is_attached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("api.ws_gateway.HEARTBEAT_SECONDS", 0)
    directory = FakeDirectory([Beat.OK, Beat.TAKEN])
    session = make_session(FakeRedis(), FakeWebSocket(), directory)
    directory.after_first = lambda: setattr(session, "_attached", True)

    asyncio.run(session._heartbeat())

    assert directory.renewed == [False, True]