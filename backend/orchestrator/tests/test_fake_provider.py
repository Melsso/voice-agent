import asyncio

from orchestrator.llm.base import Message, TextChunk, TurnComplete
from orchestrator.llm.fake_provider import FakeProvider
from tests.fakes import tool_call, tool_result, user

TITLE = '{"title": "Example Domain"}'


async def run_turn(messages: list[Message]) -> tuple[str, Message]:
    spoken: list[str] = []
    final: Message | None = None
    async for item in FakeProvider().stream(system="", messages=messages, tools=[]):
        if isinstance(item, TextChunk):
            spoken.append(item.text)
        elif isinstance(item, TurnComplete):
            final = item.message
    assert final is not None
    return "".join(spoken), final


def test_the_first_turn_narrates_and_opens_the_page() -> None:
    spoken, turn = asyncio.run(run_turn([user("open example.com")]))

    assert spoken == turn.text == "Alright, I'll open example.com."
    assert [(c.name, c.arguments) for c in turn.tool_calls] == [
        ("open_tab", {"url": "example.com"})
    ]


def test_the_second_turn_reads_the_page() -> None:
    messages = [
        user("open example.com"),
        tool_call("a", "open_tab"),
        tool_result("a", TITLE),
    ]

    _spoken, turn = asyncio.run(run_turn(messages))

    assert [(c.name, c.arguments) for c in turn.tool_calls] == [("snapshot", {})]


def test_the_last_turn_reports_the_page_title_without_calling_a_tool() -> None:
    messages = [
        user("open example.com"),
        tool_call("a", "open_tab"),
        tool_result("a", TITLE),
        tool_call("b", "snapshot"),
        tool_result("b", TITLE),
    ]

    spoken, turn = asyncio.run(run_turn(messages))

    assert turn.tool_calls == []
    assert spoken == turn.text == "All done. The page is titled Example Domain."


def test_wait_requests_use_the_wait_tool() -> None:
    _spoken, turn = asyncio.run(run_turn([user("wait 20 seconds")]))

    assert [(c.name, c.arguments) for c in turn.tool_calls] == [("wait", {"seconds": 20.0})]


def test_anything_else_gets_the_help_message() -> None:
    spoken, turn = asyncio.run(run_turn([user("hello")]))

    assert turn.tool_calls == []
    assert spoken.startswith("I'm the scripted test model")


def test_a_discarded_turn_is_produced_again_with_the_same_step() -> None:
    messages = [user("open example.com")]

    _first_text, first = asyncio.run(run_turn(messages))
    _second_text, second = asyncio.run(run_turn(messages))

    assert [(c.name, c.arguments) for c in first.tool_calls] == [
        (c.name, c.arguments) for c in second.tool_calls
    ]