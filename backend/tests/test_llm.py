import time

import pytest

from app.llm import (
    AnthropicLLM,
    FakeLLM,
    RateGate,
    _api_message,
    _plan,
    build_llm,
    build_system,
)
from app.models import Message, RateLimited, Settings, TextChunk, ToolCall, ToolResult, TurnComplete
from tests.support import PACK, run

FORM_PAGE = """Page: Create Contact (#Contact/create)
Controls (main, 4):
[1] textbox "First Name"
[2] textbox "Last Name"
[3] textbox "Email"
[4] button "Save"
"""

FILLED_PAGE = """Page: Create Contact (#Contact/create)
Controls (main, 4):
[1] textbox "First Name" value="Ada"
[2] textbox "Last Name" value="Lovelace"
[3] textbox "Email" value="ada@example.com"
[4] button "Save"
"""

REQUEST = "Create a contact Ada Lovelace, email ada@example.com"


def asked(text: str) -> Message:
    return Message(role="user", text=text)


def called(call_id: str, name: str) -> Message:
    return Message(role="assistant", tool_calls=[ToolCall(call_id, name, {})])


def answered(call_id: str, content: str, is_error: bool = False) -> Message:
    return Message(role="user", tool_results=[ToolResult(call_id, content, is_error)])


def test_rate_gate_allows_up_to_the_limit_then_refuses() -> None:
    gate = RateGate(2)
    gate.hit()
    gate.hit()
    with pytest.raises(RateLimited) as caught:
        gate.hit()
    assert "Try again in about" in str(caught.value)


def test_rate_gate_window_expires() -> None:
    gate = RateGate(1, window_s=0.05)
    gate.hit()
    time.sleep(0.07)
    gate.hit()


def test_build_system_adds_pack_knowledge() -> None:
    assert len(build_system(PACK)) == 1
    PACK.knowledge = "Some app facts."
    try:
        blocks = build_system(PACK)
    finally:
        PACK.knowledge = ""
    assert len(blocks) == 2
    assert "Some app facts." in blocks[1]


def clear_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AGENT_ANTHROPIC_API_KEY", raising=False)


def test_build_llm_uses_the_stand_in_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_keys(monkeypatch)
    assert isinstance(build_llm(Settings(_env_file=None)), FakeLLM)


def test_build_llm_can_be_forced_to_the_stand_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert isinstance(build_llm(Settings(_env_file=None, llm="fake")), FakeLLM)


def test_build_llm_uses_the_api_when_a_key_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert isinstance(build_llm(Settings(_env_file=None)), AnthropicLLM)


def test_build_llm_refuses_a_missing_key_when_the_api_is_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_keys(monkeypatch)
    with pytest.raises(RuntimeError):
        build_llm(Settings(_env_file=None, llm="anthropic"))


def test_api_message_orders_blocks() -> None:
    message = Message(
        role="assistant",
        text="Hello",
        tool_calls=[ToolCall("c1", "goto", {"route": "#Home"})],
    )
    blocks = _api_message(message)["content"]
    assert [b["type"] for b in blocks] == ["text", "tool_use"]
    result = _api_message(answered("c1", "page", True))["content"][0]
    assert result["type"] == "tool_result"
    assert result["tool_use_id"] == "c1"
    assert result["is_error"] is True


def test_stand_in_small_talk() -> None:
    text, step = _plan([asked("hello there")])
    assert step is None
    assert "scripted" in text


def test_stand_in_goes_to_the_create_form_first() -> None:
    text, step = _plan([asked(REQUEST)])
    assert text == ""
    assert step is not None
    assert step[0] == "goto"
    assert step[1]["route"] == "#Contact/create"


def test_stand_in_fills_then_commits_then_confirms() -> None:
    history = [asked(REQUEST), called("c1", "goto"), answered("c1", FORM_PAGE)]
    _, step = _plan(history)
    assert step is not None and step[0] == "fill"
    assert step[1]["fields"] == [
        {"ref": 1, "value": "Ada"},
        {"ref": 2, "value": "Lovelace"},
        {"ref": 3, "value": "ada@example.com"},
    ]

    history += [called("c2", "fill"), answered("c2", FILLED_PAGE)]
    _, step = _plan(history)
    assert step is not None and step[0] == "commit"
    assert step[1]["ref"] == 4
    assert "Ada Lovelace" in step[1]["say"]

    history += [called("c3", "commit"), answered("c3", "outcome: saved\nrecord: #Contact/view/1")]
    text, step = _plan(history)
    assert step is None
    assert text.startswith("Saved.")


@pytest.mark.parametrize(
    ("outcome", "fragment"),
    [
        ("validation_error", "required field"),
        ("duplicate_warning", "already exists"),
        ("unknown", "could not confirm"),
    ],
)
def test_stand_in_reports_other_outcomes(outcome: str, fragment: str) -> None:
    history = [
        asked(REQUEST),
        called("c3", "commit"),
        answered("c3", f"outcome: {outcome}\nevidence: none"),
    ]
    text, step = _plan(history)
    assert step is None
    assert fragment in text.lower()


def test_stand_in_observes_after_a_pause_and_then_commits_again() -> None:
    paused = [asked(REQUEST), called("c1", "fill"), answered("c1", "paused: the user paused you")]
    _, step = _plan(paused)
    assert step is not None and step[0] == "observe"

    paused_commit = [
        asked(REQUEST),
        called("c1", "commit"),
        answered("c1", "paused: the user paused you; nothing done"),
    ]
    _, step = _plan(paused_commit)
    assert step is not None and step[0] == "observe"

    resumed = paused_commit + [called("c2", "observe"), answered("c2", FILLED_PAGE)]
    _, step = _plan(resumed)
    assert step is not None and step[0] == "commit"


def test_stand_in_stops_when_the_save_is_cancelled() -> None:
    history = [
        asked(REQUEST),
        called("c1", "commit"),
        answered("c1", "aborted: the user spoke before the save"),
    ]
    text, step = _plan(history)
    assert step is None
    assert "stopped before saving" in text


def test_stand_in_explains_what_it_did() -> None:
    history = [asked("What did you do?"), called("c1", "action_log"), answered("c1", "1. goto")]
    text, step = _plan(history[:1])
    assert step is not None and step[0] == "action_log"
    text, step = _plan(history)
    assert step is None
    assert text.startswith("Here is what I did.")


def test_stand_in_reports_tool_errors() -> None:
    history = [asked(REQUEST), called("c1", "goto"), answered("c1", "error: blocked", True)]
    text, step = _plan(history)
    assert step is None
    assert "problem" in text


def test_stand_in_stream_yields_text_then_a_final_message() -> None:
    async def scenario() -> list[object]:
        items: list[object] = []
        async for item in FakeLLM().stream(system=[], messages=[asked("hello")], tools=[]):
            items.append(item)
        return items

    items = run(scenario())
    assert isinstance(items[-1], TurnComplete)
    assert all(isinstance(item, TextChunk) for item in items[:-1])
