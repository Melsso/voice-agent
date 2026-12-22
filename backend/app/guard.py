import logging
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Rule:
    limit: int
    window_s: float


RULES: dict[str, tuple[Rule, ...]] = {
    "http": (Rule(30, 1.0), Rule(240, 60.0)),
    "connect": (Rule(4, 10.0), Rule(10, 60.0)),
}
BAN_BASE_S = 300
BAN_MAX_S = 86_400
MAX_TRACKED = 5_000
HORIZON_S = max(rule.window_s for rules in RULES.values() for rule in rules)


class Guard:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._until: dict[str, float] = {}
        self._strikes: dict[str, int] = {}

    def blocked(self, client: str) -> int:
        return self._ban_left(client, self._clock())

    def hit(self, client: str, kind: str) -> int:
        now = self._clock()
        left = self._ban_left(client, now)
        if left:
            return left
        if len(self._hits) > MAX_TRACKED:
            self._prune(now)
        rules = RULES[kind]
        hits = self._hits.setdefault((client, kind), deque())
        horizon = max(rule.window_s for rule in rules)
        while hits and now - hits[0] >= horizon:
            hits.popleft()
        hits.append(now)
        for rule in rules:
            recent = sum(1 for stamp in hits if now - stamp < rule.window_s)
            if recent > rule.limit:
                return self._ban(client, kind, now, rule)
        return 0

    def _ban_left(self, client: str, now: float) -> int:
        until = self._until.get(client)
        if until is None:
            return 0
        if now >= until:
            del self._until[client]
            return 0
        return math.ceil(until - now)

    def _ban(self, client: str, kind: str, now: float, rule: Rule) -> int:
        strikes = self._strikes.get(client, 0) + 1
        self._strikes[client] = strikes
        seconds = min(BAN_BASE_S << (2 * min(strikes - 1, 10)), BAN_MAX_S)
        self._until[client] = now + seconds
        for name in RULES:
            self._hits.pop((client, name), None)
        logger.warning(
            "guard: blocked %s for %d s after too many %s events (over %d in %g s)",
            client,
            seconds,
            kind,
            rule.limit,
            rule.window_s,
        )
        return seconds

    def _prune(self, now: float) -> None:
        for key in [k for k, stamps in self._hits.items() if not stamps or now - stamps[-1] >= HORIZON_S]:
            del self._hits[key]
        for client in [c for c, until in self._until.items() if now >= until]:
            del self._until[client]
