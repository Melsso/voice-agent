from app.llm import _plan, wants_stop
from app.models import Message, ToolCall, ToolResult


def _history(result: ToolResult, text: str = "") -> list[Message]:
    return [
        Message(role="user", text="create a contact Ada Lovelace"),
        Message(role="assistant", tool_calls=[ToolCall("c1", "fill", {})]),
        Message(role="user", text=text, tool_results=[result]),
    ]


def test_stop_inside_an_interrupted_tool_result_ends_the_turn() -> None:
    result = ToolResult(
        "c1",
        "interrupted: completed First Name=\"Ada\"; the user said: stop. "
        "The page may be half-changed: call observe before acting again.",
    )
    text, step = _plan(_history(result))
    assert step is None
    assert "stopped" in text


def test_stop_merged_between_tools_ends_the_turn() -> None:
    text, step = _plan(_history(ToolResult("c1", "filled First Name=\"Ada\""), "hold on"))
    assert step is None
    assert "stopped" in text


def test_a_correction_is_not_a_stop() -> None:
    last = Message(
        role="user", tool_results=[ToolResult("c1", "interrupted: nothing done; the user said: make it Eve. The page may")]
    )
    assert not wants_stop(last)


def test_notes_about_interrupted_speech_are_not_a_stop() -> None:
    note = '[you were interrupted while saying: "Saving Ada. Say stop to change anything."]'
    last = Message(role="user", text=note, tool_results=[ToolResult("c1", "ok")])
    assert not wants_stop(last)


def test_lowercase_transcript_is_understood() -> None:
    from app.llm import _person

    assert _person("create a contact ada lovelace ada@example.com") == (
        "Ada",
        "Lovelace",
        "ada@example.com",
    )


def test_interruption_notes_are_not_requests() -> None:
    from app.llm import _person

    note = '[you were interrupted while saying: "Try: create a contact Ada Lovelace."]'
    assert _person(note) is None
    assert _person(note + "\nmake it Eve") is None


def test_bare_stop_gets_no_reply() -> None:
    last = Message(
        role="user",
        text='[you were interrupted while saying: "I am the scripted test model."]\nstop',
    )
    text, step = _plan([last])
    assert text == ""
    assert step is None


def test_stop_with_a_new_request_still_runs_the_request() -> None:
    last = Message(role="user", text="stop. create a contact Bob Smith")
    _, step = _plan([last])
    assert step is not None
    assert step[0] == "goto"
