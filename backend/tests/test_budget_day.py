from app.budget import Budget, next_midnight


def test_a_visitor_is_capped_per_day_even_when_slow() -> None:
    now = [next_midnight(1_000_000.0) + 60]
    budget = Budget(per_hour=100, per_day=100, clock=lambda: now[0], per_visitor_day=3)
    for _ in range(3):
        assert budget.admit("a").allowed
        now[0] += 3700
    verdict = budget.admit("a")
    assert not verdict.allowed
    assert verdict.reason == "visitor"
    assert budget.admit("b").allowed
