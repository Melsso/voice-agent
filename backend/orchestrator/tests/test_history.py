import asyncio
from typing import Any, cast

from orchestrator.history import HistoryStore, compact
from tests.fakes import assistant, tool_call, tool_result, user


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str) -> None:
        self.data[key] = value


def test_compact_trims_old_tool_output_but_keeps_recent_output() -> None:
    history = [user("go")]
    for index in range(6):
        history += [tool_call(f"c{index}"), tool_result(f"c{index}", "x" * 5000)]

    compact(history, max_messages=60)

    assert len(history) == 13
    assert history[2].tool_results[0].content.endswith("[older output trimmed]")
    assert len(history[2].tool_results[0].content) < 1000
    assert len(history[-1].tool_results[0].content) == 5000


def test_compact_never_starts_with_an_orphaned_tool_result() -> None:
    history = [
        user("one"),
        assistant("r1"),
        user("two"),
        tool_call("c1"),
        tool_result("c1"),
        assistant("r2"),
    ]

    compact(history, max_messages=4)

    assert len(history) == 4
    assert history[0].role == "user"
    assert history[0].text == "two"
    assert not history[0].tool_results


def test_compact_drops_everything_rather_than_keep_a_broken_start() -> None:
    history = [
        user("one"),
        assistant("r1"),
        user("two"),
        tool_call("c1"),
        tool_result("c1"),
        assistant("r2"),
    ]

    compact(history, max_messages=3)

    assert history == []


def test_history_survives_a_save_and_load() -> None:
    redis = FakeRedis()
    store = HistoryStore(cast(Any, redis), max_messages=60)
    history = [
        user("open example.com"),
        tool_call("c1", "open_tab"),
        tool_result("c1", '{"title": "Example Domain"}'),
        assistant("Done."),
    ]

    asyncio.run(store.save("s1", history))
    loaded = asyncio.run(store.load("s1"))

    assert loaded == history


def test_unreadable_history_starts_fresh() -> None:
    redis = FakeRedis()
    redis.data["history:s1"] = "not json"
    store = HistoryStore(cast(Any, redis), max_messages=60)

    assert asyncio.run(store.load("s1")) == []