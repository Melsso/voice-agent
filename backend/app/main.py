import asyncio
import contextlib
import importlib.util
import logging
import mimetypes
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from playwright.async_api import Error as PlaywrightError
from pydantic import ValidationError
from starlette.responses import Response
from starlette.websockets import WebSocketDisconnect, WebSocketState

from app.agent import Agent, Inbox, Narrator
from app.browser import ActionError, BrowserHost, BrowserSession, Screencast
from app.budget import Budget, BudgetedLLM, client_id
from app.guard import Guard
from app.llm import LLM, AnthropicLLM, build_llm, build_system
from app.models import (
    Action,
    AgentText,
    Error,
    History,
    LlmStatus,
    Pack,
    Pause,
    Resume,
    ServerMessage,
    SessionStatus,
    Settings,
    SpeakDone,
    SpeechEnd,
    SpeechStart,
    State,
    Stop,
    Transcript,
    UserInput,
    client_message_adapter,
    to_json,
)
from app.speech import SpeechEngine, VoiceChannel
from app.speech_remote import load_speech
from app.tools import Toolbox

logger = logging.getLogger(__name__)

WS_MAX_BYTES = 1024 * 1024
CLOSE_NORMAL = 1000
MAX_REPLAY = 400
STATIC_PATHS = frozenset({"/", "/favicon.ico"})
STATIC_PREFIXES = ("/assets/", "/vad/")
GREETING_LIVE = (
    "Hi, I am your CRM assistant. I can create, find, edit and delete contacts, "
    "and you can interrupt me at any time. What would you like to do?"
)
GREETING_SCRIPTED = (
    "Hi. The AI model is off, so I am the scripted assistant. I can only create "
    "a contact from a first and last name, or tell you what I did."
)

mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")


async def _close(ws: WebSocket) -> None:
    with contextlib.suppress(Exception):
        await ws.close(code=CLOSE_NORMAL)


def load_pack(name: str, packs_dir: Path) -> Pack:
    path = packs_dir / name / "pack.py"
    spec = importlib.util.spec_from_file_location(f"pack_{name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load pack {name!r} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pack = getattr(module, "PACK", None)
    if not isinstance(pack, Pack):
        raise RuntimeError(f"{path} must define PACK = Pack(...)")
    return pack


def _is_static(path: str) -> bool:
    return path in STATIC_PATHS or path.startswith(STATIC_PREFIXES)


class Outbox:
    def __init__(self, ws: WebSocket | None = None) -> None:
        self._ws = ws
        self._lock = asyncio.Lock()
        self._log: list[ServerMessage] = []
        self._state: State | None = None
        self._llm: LlmStatus | None = None
        self._frame: bytes | None = None

    def attach(self, ws: WebSocket | None) -> None:
        self._ws = ws

    async def send(self, message: ServerMessage) -> None:
        self._remember(message)
        await self._write(message)

    async def send_frame(self, frame: bytes) -> None:
        self._frame = frame
        async with self._lock:
            ws = self._ws
            if ws is not None and ws.application_state == WebSocketState.CONNECTED:
                with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                    await ws.send_bytes(frame)

    async def replay(self) -> None:
        if self._log:
            dumped = [m.model_dump(mode="json", exclude_none=True) for m in self._log]
            await self._write(History(messages=dumped))
        if self._llm is not None:
            await self._write(self._llm)
        if self._state is not None:
            await self._write(self._state)
        if self._frame is not None:
            await self.send_frame(self._frame)

    async def _write(self, message: ServerMessage) -> None:
        async with self._lock:
            ws = self._ws
            if ws is not None and ws.application_state == WebSocketState.CONNECTED:
                with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                    await ws.send_text(to_json(message))

    def _remember(self, message: ServerMessage) -> None:
        if isinstance(message, State):
            self._state = message
        elif isinstance(message, LlmStatus):
            self._llm = message
        elif isinstance(message, AgentText):
            last = self._log[-1] if self._log else None
            if isinstance(last, AgentText) and last.turn == message.turn:
                self._log[-1] = AgentText(delta=last.delta + message.delta, turn=message.turn)
            else:
                self._log.append(message)
        elif isinstance(message, Transcript | Action):
            self._log.append(message)
        if len(self._log) > MAX_REPLAY:
            del self._log[: len(self._log) - MAX_REPLAY]


class Session:
    def __init__(
        self,
        outbox: Outbox,
        host: BrowserHost,
        settings: Settings,
        llm: LLM,
        system: list[str],
        speech: SpeechEngine | None,
    ) -> None:
        self._outbox = outbox
        self._host = host
        self._settings = settings
        self._llm = llm
        self._system = system
        self._speech = speech
        self.voice: VoiceChannel | None = None
        self.browser: BrowserSession | None = None
        self.agent: Agent | None = None
        self._pump: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self.browser = await self._host.open_session()
        try:
            screencast = await self.browser.start_screencast()
            await self.browser.show(caption="Browser ready")
            self.agent = self._make_agent(self.browser)
            if self._speech is not None:
                self.voice = VoiceChannel(self._speech, self.agent, self._outbox.send)
        except BaseException:
            await self.close()
            raise
        self._pump = asyncio.create_task(self._pump_frames(screencast))

    async def greet(self, live: bool) -> None:
        if self.agent is None:
            return
        text = GREETING_LIVE if live else GREETING_SCRIPTED
        await self._outbox.send(AgentText(delta=text, turn=0))
        self.agent.narrator.say(text)

    def _make_agent(self, browser: BrowserSession) -> Agent:
        inbox = Inbox()
        narrator = Narrator(self._emit_speech)
        toolbox = Toolbox(
            session=browser,
            pack=self._host.pack,
            inbox=inbox,
            narrator=narrator,
            emit=self._outbox.send,
            stop_window_s=self._settings.stop_window_s,
        )
        return Agent(
            llm=self._llm,
            toolbox=toolbox,
            inbox=inbox,
            narrator=narrator,
            emit=self._outbox.send,
            system=self._system,
            max_tool_calls=self._settings.max_tool_calls,
        )

    async def _emit_speech(self, message: ServerMessage) -> None:
        if self.voice is None:
            await self._outbox.send(message)
        else:
            await self.voice.emit(message)

    async def _pump_frames(self, screencast: Screencast) -> None:
        async for frame in screencast.frames(self._settings.screencast_max_fps):
            await self._outbox.send_frame(frame)

    async def close(self) -> None:
        agent, self.agent = self.agent, None
        voice, self.voice = self.voice, None
        if voice is not None:
            await voice.close()
        if agent is not None:
            await agent.stop()
        pump, self._pump = self._pump, None
        if pump is not None:
            pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pump
        browser, self.browser = self.browser, None
        if browser is not None:
            await browser.close()


class Live:
    def __init__(
        self,
        session: Session,
        outbox: Outbox,
        metered: BudgetedLLM | None,
        ttl_s: float,
        on_end: Callable[["Live"], None],
    ) -> None:
        self.session = session
        self.outbox = outbox
        self.metered = metered
        self.ttl_s = ttl_s
        self.ws: WebSocket | None = None
        self.ended = False
        self._started = time.monotonic()
        self._on_end = on_end
        self._expiry = asyncio.create_task(self._expire())

    @property
    def elapsed_s(self) -> int:
        return int(time.monotonic() - self._started)

    def status(self) -> SessionStatus:
        return SessionStatus(
            status="ready",
            voice=self.session.voice is not None,
            elapsed_s=self.elapsed_s,
            ttl_s=int(self.ttl_s),
        )

    async def _expire(self) -> None:
        await asyncio.sleep(self.ttl_s)
        await self.end("The session time limit was reached.")

    async def end(self, message: str | None = None) -> None:
        if self.ended:
            return
        self.ended = True
        self._on_end(self)
        if self._expiry is not asyncio.current_task():
            self._expiry.cancel()
        await self.outbox.send(SessionStatus(status="ended", message=message))
        ws, self.ws = self.ws, None
        self.outbox.attach(None)
        if ws is not None:
            await _close(ws)
        await self.session.close()


async def _end_socket(ws: WebSocket, message: str) -> None:
    await Outbox(ws).send(SessionStatus(status="ended", message=message))
    await _close(ws)


async def _refuse(ws: WebSocket, seconds: int) -> None:
    minutes = max(1, round(seconds / 60))
    await _end_socket(ws, f"Too many requests from your address. Try again in about {minutes} min.")


async def _start_session(app: FastAPI, outbox: Outbox, llm: LLM) -> Session | None:
    session = Session(
        outbox,
        app.state.host,
        app.state.settings,
        llm,
        app.state.system,
        app.state.speech,
    )
    try:
        await session.start()
    except (PlaywrightError, ActionError):
        logger.exception("could not start the browser session")
        return None
    return session


def _forget(app: FastAPI, live: Live) -> None:
    if app.state.live is live:
        app.state.live = None


async def _take_over(live: Live, ws: WebSocket, client: str) -> None:
    previous, live.ws = live.ws, ws
    live.outbox.attach(ws)
    if previous is not None:
        with contextlib.suppress(Exception):
            await previous.send_text(
                to_json(
                    SessionStatus(
                        status="ended", message="Another visitor took over this session."
                    )
                )
            )
        await _close(previous)
    await live.outbox.send(live.status())
    await live.outbox.replay()
    if live.metered is not None:
        live.metered.switch_visitor(client)
        await live.metered.announce()
    agent = live.session.agent
    if agent is not None:
        agent.speech_failed()
        if agent.busy:
            await agent.pause()


async def _join(app: FastAPI, ws: WebSocket, client: str, takeover: bool) -> Live | None:
    live: Live | None = app.state.live
    if live is not None:
        if not takeover:
            await _end_socket(
                ws, "A session is already running. Open the page again and choose to take it over."
            )
            return None
        await _take_over(live, ws, client)
        return live

    outbox = Outbox(ws)
    await outbox.send(SessionStatus(status="starting"))
    llm: LLM = app.state.llm
    metered: BudgetedLLM | None = None
    if app.state.budget is not None:
        metered = BudgetedLLM(llm, app.state.budget, client, outbox.send)
        llm = metered
    session = await _start_session(app, outbox, llm)
    if session is None:
        await _end_socket(ws, "Could not start the browser. Please try again.")
        return None
    live = Live(
        session,
        outbox,
        metered,
        app.state.settings.session_ttl_s,
        lambda ended: _forget(app, ended),
    )
    live.ws = ws
    app.state.live = live
    await outbox.send(live.status())
    announced = metered is not None and await metered.announce()
    await session.greet(announced)
    return live


async def _receive_loop(
    ws: WebSocket, outbox: Outbox, session: Session | None, live: Live | None
) -> None:
    while True:
        try:
            frame = await ws.receive()
        except (WebSocketDisconnect, RuntimeError):
            return
        if frame["type"] == "websocket.disconnect":
            return
        if live is not None and live.ws is not ws:
            return
        data = frame.get("bytes")
        if data is not None:
            if session is not None and session.agent is not None:
                session.agent.inbox.extend_hold()
            if session is not None and session.voice is not None:
                await session.voice.feed(data)
            continue
        text = frame.get("text")
        if text is None:
            continue
        try:
            message = client_message_adapter.validate_json(text)
        except ValidationError:
            await outbox.send(Error(message="invalid message"))
            continue
        if isinstance(message, Stop):
            await outbox.send(SessionStatus(status="ended"))
            await _close(ws)
            return
        agent = session.agent if session is not None else None
        if agent is None:
            if isinstance(message, UserInput):
                await outbox.send(Error(message="The agent is not connected yet."))
            continue
        if isinstance(message, UserInput):
            await agent.on_user_text(message.text)
        elif isinstance(message, SpeechStart):
            agent.speech_start()
        elif isinstance(message, SpeechEnd):
            agent.speech_failed()
        elif isinstance(message, SpeakDone):
            agent.speak_done(message.id)
            if session is not None and session.voice is not None:
                session.voice.speak_done(message.id)
        elif isinstance(message, Pause):
            await agent.pause()
        elif isinstance(message, Resume):
            await agent.resume()


def create_app(
    settings: Settings | None = None,
    start_browser: bool = False,
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(instance: FastAPI) -> AsyncIterator[None]:
        if not start_browser:
            yield
            return
        pack = load_pack(settings.pack, settings.packs_dir)
        llm = build_llm(settings)
        instance.state.llm = llm
        instance.state.budget = (
            Budget(
                settings.visitor_calls_per_hour,
                settings.daily_calls,
                total=settings.total_calls,
                per_visitor_day=settings.visitor_calls_per_day,
            )
            if isinstance(llm, AnthropicLLM)
            else None
        )
        speech = await load_speech(settings)
        instance.state.speech = speech
        instance.state.system = build_system(pack)
        host = BrowserHost(pack, settings)
        await host.start()
        instance.state.host = host
        try:
            yield
        finally:
            running: Live | None = instance.state.live
            if running is not None:
                await running.end("The server is shutting down.")
            instance.state.host = None
            await host.stop()
            if speech is not None:
                await speech.close()

    app = FastAPI(title="Voice agent", lifespan=lifespan)
    app.state.settings = settings
    app.state.host = None
    app.state.llm = None
    app.state.budget = None
    app.state.guard = Guard() if settings.guard else None
    app.state.speech = None
    app.state.system = []
    app.state.live = None
    app.state.join_lock = asyncio.Lock()

    @app.middleware("http")
    async def throttle_http(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        guard: Guard | None = app.state.guard
        if guard is not None:
            left = guard.hit(client_id(request), "http")
            if left and not _is_static(request.url.path):
                return JSONResponse(
                    {"error": "too_many_requests", "retry_after": left},
                    status_code=429,
                    headers={"Retry-After": str(left)},
                )
        return await call_next(request)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/status")
    async def status() -> dict[str, Any]:
        running: Live | None = app.state.live
        ttl = app.state.settings.session_ttl_s
        if running is None:
            return {"state": "free", "ttl_s": ttl}
        return {"state": "busy", "elapsed_s": running.elapsed_s, "ttl_s": ttl}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        guard: Guard | None = app.state.guard
        client = client_id(ws)
        logging.getLogger("uvicorn.error").info("websocket client %s", client)
        if guard is not None:
            left = guard.hit(client, "connect")
            if left:
                await _refuse(ws, left)
                return
        if app.state.host is None:
            outbox = Outbox(ws)
            await outbox.send(SessionStatus(status="ready", voice=False))
            await _receive_loop(ws, outbox, None, None)
            return
        live: Live | None = None
        try:
            async with app.state.join_lock:
                live = await _join(app, ws, client, ws.query_params.get("takeover") == "1")
            if live is not None:
                await _receive_loop(ws, live.outbox, live.session, live)
        finally:
            if live is not None and live.ws is ws:
                await live.end()

    if settings.ui_dist.is_dir():
        app.mount("/", StaticFiles(directory=settings.ui_dist, html=True), name="ui")
    return app


app = create_app(start_browser=True)


def main() -> None:
    settings = Settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, ws_max_size=WS_MAX_BYTES)


if __name__ == "__main__":
    main()
