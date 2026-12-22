import asyncio
import itertools
import logging
import re
from collections.abc import Coroutine
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol

from app.llm import LLM
from app.matching import strip_ids
from app.models import (
    AgentText,
    Emit,
    Error,
    Message,
    RateLimited,
    Speak,
    SpeakStop,
    State,
    StateValue,
    TextChunk,
    ToolCall,
    ToolOutcome,
    ToolResult,
    ToolSpec,
    Transcript,
    TurnComplete,
)

logger = logging.getLogger(__name__)

OMITTED = "[older observation omitted]"
KEEP_OBSERVATIONS = 2
MAX_USER_TEXT = 500
HOLD_TIMEOUT_S = 20.0
SPEAK_TIMEOUT_BASE_S = 5.0
SPEAK_TIMEOUT_PER_WORD_S = 0.5

Exit = Literal["done", "paused", "stopped"]

_AFFIRMATION_WORD = (
    r"(?:yes|yeah|yep|yup|ok|okay|alright|fine|please|go ahead|go on|save it|do it|sure|"
    r"correct|right|that.s right|sounds good|looks good|delete it|delete|deleted|"
    r"remove it|remove|create it|create|created|save|saved|confirm|confirmed|"
    r"proceed|go for it)"
)
_AFFIRMATION = re.compile(
    rf"^\s*{_AFFIRMATION_WORD}(?:[\s,.!]+{_AFFIRMATION_WORD})*[\s,.!]*$", re.IGNORECASE
)
_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+")


def is_affirmation(text: str) -> bool:
    return _AFFIRMATION.match(text) is not None


class Interrupted(Exception):
    def __init__(self, utterances: list[str]) -> None:
        super().__init__("the user spoke")
        self.utterances = utterances


class PauseRequested(Exception):
    pass


class StopRequested(Exception):
    pass


@dataclass(frozen=True)
class Utterance:
    text: str


class Inbox:
    def __init__(self, hold_timeout_s: float = HOLD_TIMEOUT_S) -> None:
        self._items: list[Utterance] = []
        self._waiters: set[asyncio.Future[None]] = set()
        self._hold_timeout_s = hold_timeout_s
        self._speech_epoch = 0
        self.pushed = 0
        self.speaking = False
        self.paused = False
        self.stopped = False

    def push(self, item: Utterance) -> None:
        self._items.append(item)
        self.pushed += 1
        self.speaking = False
        self._notify()

    def speech_start(self) -> None:
        self.speaking = True
        self._speech_epoch += 1
        epoch = self._speech_epoch
        asyncio.get_running_loop().call_later(self._hold_timeout_s, self._expire_hold, epoch)
        self._notify()

    def release_speech(self) -> None:
        self.speaking = False
        self._notify()

    def extend_hold(self) -> None:
        if not self.speaking:
            return
        self._speech_epoch += 1
        epoch = self._speech_epoch
        asyncio.get_running_loop().call_later(self._hold_timeout_s, self._expire_hold, epoch)

    def pause(self) -> None:
        self.paused = True
        self._notify()

    def resume(self) -> None:
        self.paused = False
        self._notify()

    def stop(self) -> None:
        self.stopped = True
        self._notify()

    def _expire_hold(self, epoch: int) -> None:
        if self.speaking and epoch == self._speech_epoch:
            self.release_speech()

    @property
    def has_pending(self) -> bool:
        return bool(self._items)

    def peek(self) -> list[Utterance]:
        return list(self._items)

    def take_all(self) -> list[Utterance]:
        items, self._items = self._items, []
        return items

    def raise_if_control(self) -> None:
        if self.stopped:
            raise StopRequested
        if self.paused:
            raise PauseRequested

    def _notify(self) -> None:
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(None)

    async def wait_change(self, timeout: float | None = None) -> None:
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiters.add(waiter)
        try:
            await asyncio.wait_for(waiter, timeout)
        except TimeoutError:
            pass
        finally:
            self._waiters.discard(waiter)

    async def wait_attention(self) -> None:
        while not (self._items or self.speaking or self.paused or self.stopped):
            await self.wait_change()

    async def wait_released(self) -> Literal["ok", "paused", "stopped"]:
        while True:
            if self.stopped:
                return "stopped"
            if self.paused:
                return "paused"
            if not self.speaking:
                return "ok"
            await self.wait_change()


class SentenceChunker:
    def __init__(self, min_chars: int = 20) -> None:
        self._min_chars = min_chars
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        sentences: list[str] = []
        while True:
            boundary = next(
                (m for m in _BOUNDARY.finditer(self._buffer) if m.start() >= self._min_chars),
                None,
            )
            if boundary is None:
                break
            sentence = self._buffer[: boundary.start()].strip()
            self._buffer = self._buffer[boundary.end() :]
            if sentence:
                sentences.append(sentence)
        return sentences

    def flush(self) -> str | None:
        rest = self._buffer.strip()
        self._buffer = ""
        return rest or None


class Ticket:
    def __init__(self, ticket_id: str, text: str) -> None:
        self.id = ticket_id
        self.text = text
        self.has_started = False
        self.completed = False
        self.finished = asyncio.Event()
        self._started = asyncio.Event()

    async def wait_started(self) -> None:
        await self._started.wait()

    async def wait_finished(self) -> bool:
        await self.finished.wait()
        return self.completed

    def start(self) -> None:
        self.has_started = True
        self._started.set()

    def finish(self, completed: bool) -> None:
        if self.finished.is_set():
            return
        self.completed = completed
        self._started.set()
        self.finished.set()


class Narrator:
    def __init__(self, emit: Emit) -> None:
        self._emit = emit
        self._queue: asyncio.Queue[Ticket] = asyncio.Queue()
        self._tickets: dict[str, Ticket] = {}
        self._ids = itertools.count(1)
        self._idle = asyncio.Event()
        self._idle.set()
        self._worker: asyncio.Task[None] | None = None
        self._background: set[asyncio.Task[None]] = set()
        self._closed = False

    @property
    def busy(self) -> bool:
        return bool(self._tickets)

    def say(self, text: str) -> Ticket:
        ticket = Ticket(f"s{next(self._ids)}", text)
        self._tickets[ticket.id] = ticket
        self._idle.clear()
        self._queue.put_nowait(ticket)
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run())
        return ticket

    def done(self, ticket_id: str) -> None:
        ticket = self._tickets.get(ticket_id)
        if ticket is not None:
            self._settle(ticket, True)

    async def drain(self) -> None:
        await self._idle.wait()

    def stop(self) -> None:
        pending = list(self._tickets.values())
        for ticket in pending:
            self._settle(ticket, False)
        if pending:
            self._spawn(self._send_stop())

    async def close(self) -> None:
        self._closed = True
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def _send_stop(self) -> None:
        await self._emit(SpeakStop())

    def _spawn(self, coroutine: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(coroutine)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _settle(self, ticket: Ticket, completed: bool) -> None:
        ticket.finish(completed)
        self._tickets.pop(ticket.id, None)
        if not self._tickets:
            self._idle.set()

    async def _run(self) -> None:
        while not self._closed:
            ticket = await self._queue.get()
            if ticket.finished.is_set():
                continue
            ticket.start()
            await self._emit(Speak(id=ticket.id, text=ticket.text))
            timeout = SPEAK_TIMEOUT_BASE_S + len(ticket.text.split()) * SPEAK_TIMEOUT_PER_WORD_S
            try:
                await asyncio.wait_for(ticket.finished.wait(), timeout)
            except TimeoutError:
                self._settle(ticket, True)


class ToolRunner(Protocol):
    def specs(self) -> list[ToolSpec]: ...

    async def call(self, name: str, args: dict[str, Any]) -> ToolOutcome: ...


async def _cancel(*tasks: "asyncio.Task[Any]") -> None:
    for task in tasks:
        if not task.done():
            task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


class Agent:
    def __init__(
        self,
        *,
        llm: LLM,
        toolbox: ToolRunner,
        inbox: Inbox,
        narrator: Narrator,
        emit: Emit,
        system: list[str],
        max_tool_calls: int = 40,
    ) -> None:
        self._llm = llm
        self.toolbox = toolbox
        self.inbox = inbox
        self.narrator = narrator
        self._emit = emit
        self._system = system
        self._max_tool_calls = max_tool_calls
        self.history: list[Message] = []
        self._notes: list[str] = []
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._turn = 0
        self._tickets: list[Ticket] = []
        self._tool_calls = 0
        self._last_state: StateValue | None = None
        self._resumable = False

    @property
    def busy(self) -> bool:
        return self._running

    async def on_user_text(self, text: str) -> None:
        text = text.strip()[:MAX_USER_TEXT]
        if not text:
            return
        self.narrator.stop()
        self.inbox.push(Utterance(text))
        await self._emit(Transcript(text=text))
        if not self._running and not self.inbox.paused and not self.inbox.stopped:
            self._start()

    def speech_start(self) -> None:
        self.narrator.stop()
        self.inbox.speech_start()

    def speech_failed(self) -> None:
        self.inbox.release_speech()

    def speak_done(self, ticket_id: str) -> None:
        self.narrator.done(ticket_id)

    async def pause(self) -> None:
        self.inbox.pause()
        self.narrator.stop()
        if not self._running:
            await self._state("paused")

    async def resume(self) -> None:
        if not self.inbox.paused:
            return
        self.inbox.resume()
        if self._running:
            return
        resumable, self._resumable = self._resumable, False
        if not (resumable or self.inbox.has_pending):
            await self._state("idle")
            return
        if resumable:
            self._notes.append("[the user pressed resume]")
        self._start()

    async def stop(self) -> None:
        self.inbox.stop()
        self.narrator.stop()
        task, self._task = self._task, None
        if task is not None:
            await _cancel(task)
        await self.narrator.close()

    def _start(self) -> None:
        self._running = True
        self._tool_calls = 0
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        reason: Exit = "done"
        try:
            reason = await self._loop()
        except RateLimited as exc:
            await self._emit(Error(message=str(exc)))
        except Exception:
            logger.exception("agent loop failed")
            await self._emit(Error(message="Something went wrong inside the agent."))
        self._running = False
        if reason == "stopped":
            return
        if reason == "paused":
            self._notes.append("[the user paused you]")
            self._resumable = True
        await self._state("paused" if reason == "paused" else "idle")

    async def _loop(self) -> Exit:
        while True:
            if self.inbox.speaking:
                await self._state("held")
            released = await self.inbox.wait_released()
            if released != "ok":
                return released
            self._merge_pending()
            if not self.history or self.history[-1].role != "user":
                return "done"

            await self._state("thinking")
            message = await self._generate()
            if message is None:
                continue
            self.history.append(message)

            if not message.tool_calls:
                if await self._finish_speaking():
                    continue
                return "done"

            halt = await self._run_tool(message.tool_calls[0])
            if halt is not None:
                return halt

    def _merge_pending(self) -> None:
        parts = list(self._notes)
        self._notes.clear()
        parts += [u.text for u in self.inbox.take_all()]
        if not parts:
            return
        text = "\n".join(parts)
        if self.history and self.history[-1].role == "user":
            last = self.history[-1]
            last.text = f"{last.text}\n{text}" if last.text else text
        else:
            self.history.append(Message(role="user", text=text))

    async def _generate(self) -> Message | None:
        self._turn += 1
        self._tickets = []
        generation = asyncio.create_task(self._stream_turn(self._turn))
        attention = asyncio.create_task(self.inbox.wait_attention())
        try:
            done, _ = await asyncio.wait(
                {generation, attention}, return_when=asyncio.FIRST_COMPLETED
            )
            if generation in done:
                return generation.result()
        finally:
            await _cancel(generation, attention)
        self._note_interrupted_speech()
        self.narrator.stop()
        return None

    async def _stream_turn(self, turn: int) -> Message:
        chunker = SentenceChunker()
        final: Message | None = None
        self._compact_history()
        async for item in self._llm.stream(
            system=self._system, messages=list(self.history), tools=self.toolbox.specs()
        ):
            if isinstance(item, TextChunk):
                await self._emit(AgentText(delta=item.text, turn=turn))
                for sentence in chunker.feed(item.text):
                    self._speak(sentence)
            elif isinstance(item, TurnComplete):
                final = item.message
        tail = chunker.flush()
        if tail:
            self._speak(tail)
        if final is None:
            raise RuntimeError("the LLM stream ended without a final message")
        return final

    def _speak(self, sentence: str) -> None:
        clean = strip_ids(sentence)
        if clean:
            self._tickets.append(self.narrator.say(clean))

    def _note_interrupted_speech(self) -> None:
        if all(t.completed for t in self._tickets):
            return
        spoken = " ".join(t.text for t in self._tickets if t.has_started)
        if spoken:
            self._notes.append(f'[you were interrupted while saying: "{spoken}"]')

    async def _finish_speaking(self) -> bool:
        if not self.narrator.busy:
            return self.inbox.has_pending
        await self._state("speaking")
        drain = asyncio.create_task(self.narrator.drain())
        attention = asyncio.create_task(self.inbox.wait_attention())
        try:
            done, _ = await asyncio.wait({drain, attention}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            await _cancel(drain, attention)
        if attention in done:
            self._note_interrupted_speech()
            self.narrator.stop()
            return True
        return self.inbox.has_pending

    async def _run_tool(self, call: ToolCall) -> Exit | None:
        await self._state("acting")
        self._tool_calls += 1
        if self._tool_calls > self._max_tool_calls:
            outcome = ToolOutcome(
                "error: the tool call limit for this task was reached. Do not call more tools: "
                "tell the user what was done and what is left.",
                is_error=True,
                outcome="error",
            )
        else:
            outcome = await self.toolbox.call(call.name, call.arguments)
        self.history.append(
            Message(
                role="user",
                tool_results=[ToolResult(call.id, outcome.content, outcome.is_error, outcome.kind)],
            )
        )
        if outcome.halt == "pause":
            return "paused"
        if outcome.halt == "stop":
            return "stopped"
        if self._tool_calls >= self._max_tool_calls + 3:
            return "done"
        return None

    def _compact_history(self) -> None:
        seen = 0
        for message in reversed(self.history):
            if not message.tool_results:
                continue
            results = list(message.tool_results)
            changed = False
            for index in range(len(results) - 1, -1, -1):
                if results[index].kind != "observe":
                    continue
                seen += 1
                if seen > KEEP_OBSERVATIONS and results[index].content != OMITTED:
                    results[index] = replace(results[index], content=OMITTED)
                    changed = True
            if changed:
                message.tool_results = results

    async def _state(self, value: StateValue) -> None:
        if value == self._last_state:
            return
        self._last_state = value
        await self._emit(State(value=value))
