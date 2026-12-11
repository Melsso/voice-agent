import asyncio
from collections import deque
from typing import Literal

from contracts import RunState

PauseReason = Literal["user", "voice"]


class RunControl:
    def __init__(self) -> None:
        self.paused = False
        self.pause_reason: PauseReason | None = None
        self.phase = RunState.THINKING
        self.pending_note: str | None = None
        self.spoken: deque[str] = deque(maxlen=4)
        self.pause_requested = asyncio.Event()
        self._resumed = asyncio.Event()
        self._resumed.set()

    def pause(self, reason: PauseReason = "user") -> None:
        self.paused = True
        self.pause_reason = reason
        self._resumed.clear()
        self.pause_requested.set()

    def resume(self) -> None:
        self.paused = False
        self.pause_reason = None
        self.pause_requested.clear()
        self._resumed.set()

    async def wait_resumed(self) -> None:
        await self._resumed.wait()

    def add_note(self, note: str) -> None:
        self.pending_note = f"{self.pending_note}\n{note}" if self.pending_note else note

    def remember(self, text: str) -> None:
        if text.strip():
            self.spoken.append(text.strip())