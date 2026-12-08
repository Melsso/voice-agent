import asyncio

import pytest

from browser_runtime.control import RunControl, StoppedByUser


async def settle() -> None:
    await asyncio.sleep(0.05)


def test_checkpoint_blocks_while_paused_and_continues_on_resume() -> None:
    async def scenario() -> None:
        control = RunControl()
        await control.pause((1, "https://a.example/"))
        waiting = asyncio.create_task(control.checkpoint())
        await settle()
        assert not waiting.done()

        await control.resume((1, "https://a.example/"))
        await asyncio.wait_for(waiting, timeout=1)

    asyncio.run(scenario())


def test_stop_raises_at_the_next_checkpoint_even_while_paused() -> None:
    async def scenario() -> None:
        control = RunControl()
        await control.pause((None, None))
        waiting = asyncio.create_task(control.checkpoint())
        await settle()

        await control.stop()
        with pytest.raises(StoppedByUser):
            await asyncio.wait_for(waiting, timeout=1)

    asyncio.run(scenario())


def test_resume_reports_whether_the_active_tab_changed() -> None:
    async def scenario() -> None:
        control = RunControl()

        await control.pause((1, "https://a.example/"))
        assert await control.resume((1, "https://a.example/")) is False

        await control.pause((1, "https://a.example/"))
        assert await control.resume((1, "https://b.example/")) is True

        assert await control.resume((2, "https://c.example/")) is False

    asyncio.run(scenario())


def test_an_ack_releases_only_the_step_it_belongs_to() -> None:
    async def scenario() -> None:
        control = RunControl()
        first, second = control.next_seq(), control.next_seq()
        waiting = asyncio.create_task(control.wait_ack(second, timeout=5))
        await settle()

        await control.ack(first)
        await settle()
        assert not waiting.done()

        await control.ack(second)
        await asyncio.wait_for(waiting, timeout=1)

    asyncio.run(scenario())


def test_wait_ack_gives_up_when_nobody_acknowledges() -> None:
    async def scenario() -> None:
        control = RunControl()
        await control.wait_ack(control.next_seq(), timeout=0.05)

    asyncio.run(scenario())


def test_stop_wakes_a_step_waiting_for_its_acknowledgement() -> None:
    async def scenario() -> None:
        control = RunControl()
        waiting = asyncio.create_task(control.wait_ack(control.next_seq(), timeout=5))
        await settle()

        await control.stop()
        with pytest.raises(StoppedByUser):
            await asyncio.wait_for(waiting, timeout=1)

    asyncio.run(scenario())


def test_reset_clears_a_previous_stop_and_sets_pacing() -> None:
    async def scenario() -> None:
        control = RunControl()
        await control.stop()
        await control.reset(pacing=True)

        await control.checkpoint()
        assert control.pacing

    asyncio.run(scenario())