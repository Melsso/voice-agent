import pytest
from pydantic import ValidationError

from contracts import (
    CancelRun,
    Narration,
    PauseRun,
    ResumeRun,
    RunState,
    SpeechBarrier,
    StartRun,
    StateChanged,
    command_adapter,
    event_adapter,
    range_entries,
    read_entries,
)


def test_commands_round_trip_by_type() -> None:
    for command in (StartRun(text="hi"), CancelRun(), PauseRun(), ResumeRun()):
        parsed = command_adapter.validate_json(command.model_dump_json())
        assert type(parsed) is type(command)
        assert parsed.session_id == command.session_id


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(ValidationError):
        command_adapter.validate_json('{"type": "launch_missiles", "session_id": "default"}')


def test_events_round_trip_by_type() -> None:
    events = (
        StateChanged(session_id="s", run_id="r", state=RunState.PAUSED),
        Narration(session_id="s", run_id="r", text="Opening a new tab"),
        SpeechBarrier(session_id="s", run_id="r", token="t1"),
    )
    for event in events:
        parsed = event_adapter.validate_json(event.model_dump_json())
        assert type(parsed) is type(event)
        assert parsed.run_id == "r"


def test_read_entries_flattens_an_xread_reply_and_decodes_bytes() -> None:
    response = [
        ["events:s", [("1-0", {"data": "a"}), (b"2-0", {b"data": b"b"})]],
    ]
    assert read_entries(response) == [("1-0", {"data": "a"}), ("2-0", {"data": "b"})]
    assert read_entries(None) == []


def test_range_entries_keeps_the_order_redis_returned() -> None:
    response = [("2-0", {"data": "b"}), ("1-0", {"data": "a"})]
    assert [entry_id for entry_id, _ in range_entries(response)] == ["2-0", "1-0"]
    assert range_entries(None) == []