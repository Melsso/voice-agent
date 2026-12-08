import asyncio

from contracts import RunState


class RunControl:
    def __init__(self) -> None:
        self.paused = False
        self.phase = RunState.THINKING
        self.pending_note: str | None = None
        self.pause_requested = asyncio.Event()
        self._resumed = asyncio.Event()
        self._resumed.set()

    def pause(self) -> None:
        self.paused = True
        self._resumed.clear()
        self.pause_requested.set()

    def resume(self) -> None:
        self.paused = False
        self.pause_requested.clear()
        self._resumed.set()

    async def wait_resumed(self) -> None:
        await self._resumed.wait()