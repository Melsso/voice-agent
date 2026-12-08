from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.fastmcp import Context

from browser_runtime.control import RunControl


class Steps:
    def __init__(self, control: RunControl, ctx: Context, ack_timeout: float) -> None:
        self._control = control
        self._ctx = ctx
        self._ack_timeout = ack_timeout
        self.completed: list[str] = []

    @property
    def _can_report(self) -> bool:
        meta = self._ctx.request_context.meta
        return meta is not None and meta.progressToken is not None

    async def checkpoint(self) -> None:
        await self._control.checkpoint()

    @asynccontextmanager
    async def step(self, narration: str) -> AsyncIterator[None]:
        await self._control.checkpoint()
        seq = self._control.next_seq()

        if self._can_report:
            await self._ctx.report_progress(
                progress=float(seq), total=None, message=narration
            )
            if self._control.pacing:
                await self._control.wait_ack(seq, self._ack_timeout)

        await self._control.checkpoint()
        yield
        self.completed.append(narration)