import asyncio
from typing import Any, cast

import pytest

from browser_runtime.control import RunControl, StoppedByUser
from browser_runtime.steps import Steps


class FakeMeta:
    progressToken = "token"


class FakeRequestContext:
    def __init__(self, meta: FakeMeta | None) -> None:
        self.meta = meta


class FakeContext:
    def __init__(self, with_progress: bool = True) -> None:
        self.request_context = FakeRequestContext(FakeMeta() if with_progress else None)
        self.reports: list[tuple[float, str | None]] = []

    async def report_progress(
        self,
        progress: float,
        total: float | None = None,
        message: str | None = None,
    ) -> None:
        self.reports.append((progress, message))


def make_steps(control: RunControl, ctx: FakeContext) -> Steps:
    return Steps(control, cast(Any, ctx), ack_timeout=5.0)


async def settle() -> None:
    await asyncio.sleep(0.05)


def test_a_step_announces_itself_and_records_completion() -> None:
    async def scenario() -> None:
        control, ctx = RunControl(), FakeContext()
        steps = make_steps(control, ctx)

        async with steps.step("Opening a new tab"):
            pass
        async with steps.step("Loading example.com"):
            pass

        assert ctx.reports == [(1.0, "Opening a new tab"), (2.0, "Loading example.com")]
        assert steps.completed == ["Opening a new tab", "Loading example.com"]

    asyncio.run(scenario())


def test_without_a_progress_token_steps_still_run_silently() -> None:
    async def scenario() -> None:
        control, ctx = RunControl(), FakeContext(with_progress=False)
        steps = make_steps(control, ctx)

        async with steps.step("Opening a new tab"):
            pass

        assert ctx.reports == []
        assert steps.completed == ["Opening a new tab"]

    asyncio.run(scenario())


def test_with_pacing_a_step_waits_for_its_narration_to_be_acknowledged() -> None:
    async def scenario() -> None:
        control, ctx = RunControl(), FakeContext()
        await control.reset(pacing=True)
        steps = make_steps(control, ctx)
        ran: list[str] = []

        async def run_step() -> None:
            async with steps.step("Setting the name"):
                ran.append("body")

        task = asyncio.create_task(run_step())
        await settle()
        assert ctx.reports == [(1.0, "Setting the name")]
        assert ran == []

        await control.ack(1)
        await asyncio.wait_for(task, timeout=1)
        assert ran == ["body"]

    asyncio.run(scenario())


def test_a_paused_step_waits_at_its_checkpoint_before_announcing() -> None:
    async def scenario() -> None:
        control, ctx = RunControl(), FakeContext()
        await control.pause((None, None))
        steps = make_steps(control, ctx)

        async def run_step() -> None:
            async with steps.step("Setting the email"):
                pass

        task = asyncio.create_task(run_step())
        await settle()
        assert ctx.reports == []
        assert not task.done()

        await control.resume((None, None))
        await asyncio.wait_for(task, timeout=1)
        assert ctx.reports == [(1.0, "Setting the email")]

    asyncio.run(scenario())


def test_stopping_during_a_step_raises_and_records_nothing() -> None:
    async def scenario() -> None:
        control, ctx = RunControl(), FakeContext()
        await control.reset(pacing=True)
        steps = make_steps(control, ctx)

        async def run_step() -> None:
            async with steps.step("Setting the name"):
                pass

        task = asyncio.create_task(run_step())
        await settle()

        await control.stop()
        with pytest.raises(StoppedByUser):
            await asyncio.wait_for(task, timeout=1)
        assert steps.completed == []

    asyncio.run(scenario())