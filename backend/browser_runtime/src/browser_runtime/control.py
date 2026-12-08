import asyncio

Fingerprint = tuple[int | None, str | None]


class StoppedByUser(Exception):
    """Raised at a checkpoint when the user stopped the run."""


class RunControl:
    def __init__(self) -> None:
        self._cond = asyncio.Condition()
        self._paused = False
        self._stopped = False
        self._pacing = False
        self._seq = 0
        self._acked = 0
        self._pause_fingerprint: Fingerprint | None = None

    @property
    def pacing(self) -> bool:
        return self._pacing

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    async def pause(self, fingerprint: Fingerprint) -> None:
        async with self._cond:
            if not self._paused:
                self._paused = True
                self._pause_fingerprint = fingerprint

    async def resume(self, fingerprint: Fingerprint) -> bool:
        async with self._cond:
            changed = (
                self._paused
                and self._pause_fingerprint is not None
                and fingerprint != self._pause_fingerprint
            )
            self._paused = False
            self._pause_fingerprint = None
            self._cond.notify_all()
            return changed

    async def stop(self) -> None:
        async with self._cond:
            self._stopped = True
            self._cond.notify_all()

    async def reset(self, pacing: bool) -> None:
        async with self._cond:
            self._paused = False
            self._stopped = False
            self._pacing = pacing
            self._pause_fingerprint = None
            self._cond.notify_all()

    async def ack(self, seq: int) -> None:
        async with self._cond:
            self._acked = max(self._acked, seq)
            self._cond.notify_all()

    async def checkpoint(self) -> None:
        async with self._cond:
            await self._cond.wait_for(lambda: self._stopped or not self._paused)
            if self._stopped:
                raise StoppedByUser

    async def wait_ack(self, seq: int, timeout: float) -> None:
        async with self._cond:
            try:
                await asyncio.wait_for(
                    self._cond.wait_for(
                        lambda: self._stopped or self._acked >= seq
                    ),
                    timeout,
                )
            except TimeoutError:
                pass
            if self._stopped:
                raise StoppedByUser