import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from starlette.requests import HTTPConnection

from app.llm import LLM, FakeLLM
from app.models import (
    Emit,
    LlmStatus,
    Message,
    StreamItem,
    TextChunk,
    ToolSpec,
    TurnComplete,
)

HOUR_S = 3600.0
LOOPBACK = frozenset({"127.0.0.1", "::1"})


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str = ""
    resets_at: float = 0.0


def next_midnight(now: float) -> float:
    local = datetime.fromtimestamp(now).astimezone()
    following = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return following.timestamp()


def client_id(ws: HTTPConnection) -> str:
    peer = ws.client.host if ws.client else "unknown"
    if peer in LOOPBACK:
        forwarded = ws.headers.get("cf-connecting-ip")
        if forwarded:
            return forwarded.strip()
    return peer


class Budget:
    def __init__(
        self,
        per_hour: int,
        per_day: int,
        clock: Callable[[], float] = time.time,
        total: int | None = None,
        per_visitor_day: int | None = None,
    ) -> None:
        self._total = total
        self._per_visitor_day = per_visitor_day
        self._visitor_day: dict[str, int] = {}
        self._spent = 0
        self._per_hour = per_hour
        self._per_day = per_day
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._locked: set[str] = set()
        self._day_end = 0.0
        self._day_calls = 0

    def peek(self, visitor: str) -> Verdict:
        return self._decide(visitor, count=False)

    def admit(self, visitor: str) -> Verdict:
        return self._decide(visitor, count=True)

    def _decide(self, visitor: str, count: bool) -> Verdict:
        now = self._clock()
        if now >= self._day_end:
            self._day_end = next_midnight(now)
            self._day_calls = 0
            self._hits.clear()
            self._locked.clear()
            self._visitor_day.clear()
        if self._total is not None and self._spent >= self._total:
            return Verdict(False, "total")
        if self._day_calls >= self._per_day:
            return Verdict(False, "daily", self._day_end)
        if visitor in self._locked:
            return Verdict(False, "visitor", self._day_end)
        if (
            self._per_visitor_day is not None
            and self._visitor_day.get(visitor, 0) >= self._per_visitor_day
        ):
            return Verdict(False, "visitor", self._day_end)
        hits = self._hits.setdefault(visitor, deque())
        while hits and now - hits[0] >= HOUR_S:
            hits.popleft()
        if len(hits) >= self._per_hour:
            self._locked.add(visitor)
            return Verdict(False, "visitor", self._day_end)
        if count:
            hits.append(now)
            self._day_calls += 1
            self._visitor_day[visitor] = self._visitor_day.get(visitor, 0) + 1
            self._spent += 1
        return Verdict(True)


def scripted_fallback(verdict: Verdict) -> str:
    who = (
        "You have used up today's share of the AI model"
        if verdict.reason == "visitor"
        else "The demo has used up today's AI model budget"
    )
    until = " until tomorrow"
    if verdict.reason == "total":
        who, until = "The demo has used up its AI model budget", ""
    return (
        f"{who}, so it is off{until}. I can still create a contact. "
        "Say create a contact Ada Lovelace, with an email if you like. "
        "You can also ask what I did."
    )


MID_TASK = (
    "I reached the AI model limit in the middle of your task, so I stopped before "
    "finishing it. Check the screen before relying on it."
)


def took_over_mid_task(messages: list[Message]) -> bool:
    results = messages[-1].tool_results
    if not results:
        return False
    scripted = results[0].call_id.startswith("fake_")
    return not scripted and not results[0].content.startswith("outcome:")


class BudgetedLLM:
    def __init__(self, real: LLM, budget: Budget, visitor: str, emit: Emit) -> None:
        self._real = real
        self._budget = budget
        self._visitor = visitor
        self._emit = emit
        self._shown: tuple[bool, str] | None = None

    def switch_visitor(self, visitor: str) -> None:
        self._visitor = visitor
        self._shown = None

    async def announce(self) -> bool:
        verdict = self._budget.peek(self._visitor)
        await self._show(verdict)
        return verdict.allowed

    async def stream(
        self,
        *,
        system: Sequence[str],
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        verdict = self._budget.admit(self._visitor)
        await self._show(verdict)
        if not verdict.allowed and took_over_mid_task(messages):
            yield TextChunk(MID_TASK)
            yield TurnComplete(Message(role="assistant", text=MID_TASK))
            return
        llm: LLM = self._real if verdict.allowed else FakeLLM(scripted_fallback(verdict))
        async for item in llm.stream(system=system, messages=messages, tools=tools):
            yield item

    async def _show(self, verdict: Verdict) -> None:
        key = (verdict.allowed, verdict.reason)
        if key == self._shown:
            return
        self._shown = key
        if verdict.allowed:
            await self._emit(LlmStatus(mode="live"))
        else:
            await self._emit(
                LlmStatus(mode="scripted", reason=verdict.reason, resets_at=verdict.resets_at)
            )
