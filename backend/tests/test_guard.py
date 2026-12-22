from app.guard import Guard


def make() -> tuple[Guard, list[float]]:
    now = [1000.0]
    return Guard(clock=lambda: now[0]), now


def test_a_steady_pace_is_never_blocked() -> None:
    guard, now = make()
    for _ in range(50):
        assert guard.hit("a", "connect") == 0
        now[0] += 10.0


def test_a_burst_blocks_only_that_client() -> None:
    guard, _ = make()
    assert all(guard.hit("a", "connect") == 0 for _ in range(4))
    left = guard.hit("a", "connect")
    assert left > 0
    assert guard.hit("a", "http") == left
    assert guard.blocked("a") == left
    assert guard.hit("b", "connect") == 0


def test_http_allows_a_page_load_and_blocks_a_flood() -> None:
    guard, _ = make()
    assert all(guard.hit("a", "http") == 0 for _ in range(30))
    assert guard.hit("a", "http") > 0


def test_the_block_expires() -> None:
    guard, now = make()
    left = 0
    for _ in range(5):
        left = guard.hit("a", "connect")
    assert left > 0
    now[0] += left + 1
    assert guard.hit("a", "connect") == 0


def test_repeat_offenders_wait_longer() -> None:
    guard, now = make()

    def burst() -> int:
        left = 0
        for _ in range(5):
            left = guard.hit("a", "connect")
        return left

    first = burst()
    now[0] += first + 1
    second = burst()
    assert second > first
