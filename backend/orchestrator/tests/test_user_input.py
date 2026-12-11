import asyncio
from typing import Any, cast

from contracts import Narration, UserInput, UserMessage

from orchestrator.interpreter import Interpreter
from orchestrator.service import OrchestratorService
from tests.fakes import FakePublisher


class FakeExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.release = asyncio.Event()

    async def run(
        self, *, session_id: str, run_id: str, history: Any, text: str, control: Any
    ) -> None:
        self.calls.append(("run", text))
        await self.release.wait()

    async def pause(
        self, *, session_id: str, run_id: str, control: Any, reason: str = "user"
    ) -> None:
        control.pause(reason)
        self.calls.append(("pause", reason))

    async def resume(self, *, session_id: str, run_id: str, control: Any) -> None:
        control.resume()
        self.calls.append(("resume",))


class FakeStore:
    async def load(self, session_id: str) -> list[Any]:
        return []

    async def save(self, session_id: str, history: list[Any]) -> None:
        return None


class FakeInterpreter:
    def __init__(self, intent: str) -> None:
        self.intent = intent

    async def interpret(self, *, goal: str, state: str, spoken: list[str], text: str) -> str:
        return self.intent


def make(
    intent: str = "ignore",
) -> tuple[OrchestratorService, FakeExecutor, FakePublisher]:
    executor, publisher = FakeExecutor(), FakePublisher()
    service = OrchestratorService(
        cast(Any, None),
        cast(Any, executor),
        cast(Any, FakeStore()),
        cast(Any, publisher),
        cast(Any, FakeInterpreter(intent)),
    )
    return service, executor, publisher


async def settle() -> None:
    await asyncio.sleep(0.05)


def test_speech_while_idle_starts_a_run() -> None:
    async def scenario() -> list[tuple[str, ...]]:
        service, _executor, _ = make()
        await service._user_input(UserInput(session_id="s", text="open example.com", source="voice"))
        await settle()
        _executor.release.set()
        await service.shutdown()
        return _executor.calls

    assert asyncio.run(scenario()) == [("run", "open example.com")]


def test_noise_while_idle_starts_nothing() -> None:
    async def scenario() -> list[tuple[str, ...]]:
        service, _executor, _ = make()
        for text in ("", "uh", "..."):
            await service._user_input(UserInput(session_id="s", text=text, source="voice"))
        await settle()
        return _executor.calls

    assert asyncio.run(scenario()) == []


def test_an_empty_utterance_ends_the_voice_hold() -> None:
    async def scenario() -> list[tuple[str, ...]]:
        service, _executor, _ = make()
        await service._user_input(UserInput(session_id="s", text="open example.com"))
        await settle()
        service._runs["s"].control.pause("voice")

        await service._user_input(UserInput(session_id="s", text="", source="voice"))
        await settle()
        _executor.release.set()
        await service.shutdown()
        return _executor.calls

    assert ("resume",) in asyncio.run(scenario())


def test_an_amendment_becomes_a_note_and_resumes_the_run() -> None:
    async def scenario() -> tuple[str | None, list[tuple[str, ...]], list[Any]]:
        service, _executor, publisher = make("amend")
        await service._user_input(UserInput(session_id="s", text="open example.com"))
        await settle()
        control = service._runs["s"].control
        control.pause("voice")

        await service._user_input(
            UserInput(session_id="s", text="also check the price", source="voice")
        )
        await settle()
        note = control.pending_note
        _executor.release.set()
        await service.shutdown()
        return note, _executor.calls, publisher.events

    note, calls, events = asyncio.run(scenario())

    assert note is not None and "also check the price" in note
    assert ("resume",) in calls
    assert any(isinstance(e, UserMessage) for e in events)
    assert any(isinstance(e, Narration) and e.run_id is None for e in events)


def test_cancelling_by_voice_ends_the_run_and_still_confirms_aloud() -> None:
    async def scenario() -> tuple[bool, list[Any]]:
        service, _executor, publisher = make("cancel")
        await service._user_input(UserInput(session_id="s", text="open example.com"))
        await settle()

        await service._user_input(UserInput(session_id="s", text="never mind", source="voice"))
        await settle()
        return "s" in service._runs, publisher.events

    still_running, events = asyncio.run(scenario())

    assert not still_running
    assert any(isinstance(e, Narration) and "cancelled" in e.text for e in events)


def test_the_interpreter_falls_back_to_pause_on_bad_answers() -> None:
    class Provider:
        def __init__(self, answer: str | Exception) -> None:
            self.answer = answer

        async def classify(self, *, system: str, prompt: str, choices: list[str]) -> str:
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    async def ask(answer: str | Exception) -> str:
        interpreter = Interpreter(cast(Any, Provider(answer)))
        return await interpreter.interpret(goal="g", state="running", spoken=[], text="x")

    assert asyncio.run(ask("amend")) == "amend"
    assert asyncio.run(ask("banana")) == "pause"
    assert asyncio.run(ask(RuntimeError("down"))) == "pause"