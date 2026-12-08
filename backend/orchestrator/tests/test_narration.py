import asyncio
from typing import Any, cast

from orchestrator.control import RunControl
from orchestrator.narration import NarrationRelay
from tests.fakes import FakePublisher, FakeRuntime, FakeSpeech


def make_relay(log: list[str], control: RunControl, pacing: bool) -> NarrationRelay:
    return NarrationRelay(
        session_id="s",
        run_id="r",
        control=control,
        runtime=cast(Any, FakeRuntime(log)),
        speech=cast(Any, FakeSpeech(log)),
        publisher=cast(Any, FakePublisher(log)),
        pacing=pacing,
    )


def test_with_pacing_each_narration_waits_for_the_previous_speech_then_acks() -> None:
    async def scenario() -> list[str]:
        log: list[str] = []
        relay = make_relay(log, RunControl(), pacing=True)
        await relay.on_progress(1.0, None, "Opening a new tab")
        await relay.on_progress(2.0, None, "Loading example.com")
        await relay.close(drain=True)
        return log

    assert asyncio.run(scenario()) == [
        "wait_idle",
        "narration:Opening a new tab",
        "ack:1",
        "wait_idle",
        "narration:Loading example.com",
        "ack:2",
    ]


def test_without_pacing_narration_is_published_without_waiting_or_acking() -> None:
    async def scenario() -> list[str]:
        log: list[str] = []
        relay = make_relay(log, RunControl(), pacing=False)
        await relay.on_progress(1.0, None, "Opening a new tab")
        await relay.close(drain=True)
        return log

    assert asyncio.run(scenario()) == ["narration:Opening a new tab"]


def test_a_paused_run_holds_narration_until_resume() -> None:
    async def scenario() -> tuple[list[str], list[str]]:
        log: list[str] = []
        control = RunControl()
        control.pause()
        relay = make_relay(log, control, pacing=False)
        await relay.on_progress(1.0, None, "Opening a new tab")
        await asyncio.sleep(0.05)
        held = list(log)

        control.resume()
        await relay.close(drain=True)
        return held, log

    held, log = asyncio.run(scenario())

    assert held == []
    assert log == ["narration:Opening a new tab"]