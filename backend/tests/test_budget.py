from app.budget import Budget, BudgetedLLM
from app.llm import FakeLLM
from app.models import LlmStatus, Message, ServerMessage, TextChunk
from tests.support import run


def test_visitor_is_locked_for_the_rest_of_the_day() -> None:
    now = [1_000_000.0]
    budget = Budget(per_hour=3, per_day=100, clock=lambda: now[0])
    assert all(budget.admit("a").allowed for _ in range(3))
    verdict = budget.admit("a")
    assert not verdict.allowed
    assert verdict.reason == "visitor"
    assert budget.admit("b").allowed
    now[0] = verdict.resets_at - 1
    assert not budget.admit("a").allowed
    now[0] = verdict.resets_at + 1
    assert budget.admit("a").allowed


def test_daily_cap_locks_everyone() -> None:
    now = [1_000_000.0]
    budget = Budget(per_hour=100, per_day=2, clock=lambda: now[0])
    assert budget.admit("a").allowed
    assert budget.admit("b").allowed
    verdict = budget.admit("c")
    assert not verdict.allowed
    assert verdict.reason == "daily"
    now[0] = verdict.resets_at + 1
    assert budget.admit("c").allowed


def test_peek_does_not_spend_a_call() -> None:
    budget = Budget(per_hour=1, per_day=10)
    assert budget.peek("a").allowed
    assert budget.peek("a").allowed
    assert budget.admit("a").allowed
    assert not budget.admit("a").allowed


async def said(llm: BudgetedLLM) -> str:
    messages = [Message(role="user", text="hello")]
    items = [item async for item in llm.stream(system=[], messages=messages, tools=[])]
    return "".join(item.text for item in items if isinstance(item, TextChunk))


def test_limited_visitor_gets_the_scripted_model_and_a_notice() -> None:
    async def scenario() -> None:
        sent: list[ServerMessage] = []

        async def emit(message: ServerMessage) -> None:
            sent.append(message)

        llm = BudgetedLLM(FakeLLM(), Budget(per_hour=1, per_day=10), "a", emit)
        first = await said(llm)
        second = await said(llm)
        assert "scripted test model" in first
        assert "until tomorrow" in second
        modes = [m.mode for m in sent if isinstance(m, LlmStatus)]
        assert modes == ["live", "scripted"]

    run(scenario())
