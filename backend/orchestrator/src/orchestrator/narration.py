import asyncio
import contextlib
import logging

from contracts import Narration

from orchestrator.control import RunControl
from orchestrator.publisher import EventPublisher
from orchestrator.runtime_control import RuntimeControl
from orchestrator.speech import SpeechSync

logger = logging.getLogger(__name__)

DRAIN_TIMEOUT_SECONDS = 5.0


class NarrationRelay:
    def __init__(
        self,
        *,
        session_id: str,
        run_id: str,
        control: RunControl,
        runtime: RuntimeControl,
        speech: SpeechSync,
        publisher: EventPublisher,
        pacing: bool,
    ) -> None:
        self._session_id = session_id
        self._run_id = run_id
        self._control = control
        self._runtime = runtime
        self._speech = speech
        self._publisher = publisher
        self._pacing = pacing
        self._queue: asyncio.Queue[tuple[int, str]] = asyncio.Queue()
        self._task = asyncio.create_task(self._run())

    async def on_progress(
        self, progress: float, total: float | None, message: str | None
    ) -> None:
        if message:
            self._queue.put_nowait((int(progress), message))

    async def _run(self) -> None:
        while True:
            seq, text = await self._queue.get()
            try:
                await self._deliver(seq, text)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Failed to deliver narration")
            finally:
                self._queue.task_done()

    async def _deliver(self, seq: int, text: str) -> None:
        await self._gate()
        if self._pacing:
            await self._speech.wait_idle(self._session_id, self._run_id)
            await self._gate()
        await self._publisher.publish(
            Narration(session_id=self._session_id, run_id=self._run_id, text=text)
        )
        self._control.remember(text)
        if self._pacing:
            await self._runtime.ack(seq)

    async def _gate(self) -> None:
        if self._control.paused:
            await self._control.wait_resumed()

    async def close(self, *, drain: bool) -> None:
        if drain:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._queue.join(), timeout=DRAIN_TIMEOUT_SECONDS)
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)