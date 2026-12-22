import queue

from app.models import Settings
from app.speech_remote import stt_candidates
from app.speech_worker import Job, _take


def _jobs(*sizes: int) -> queue.Queue[Job | None]:
    jobs: queue.Queue[Job | None] = queue.Queue()
    for index, size in enumerate(sizes, 1):
        jobs.put((index, b"x" * size))
    return jobs


def _drain(jobs: queue.Queue[Job | None], shortest_first: bool) -> list[int]:
    backlog: list[Job] = []
    order: list[int] = []
    while True:
        job = _take(jobs, backlog, shortest_first)
        if job is None:
            return order
        order.append(job[0])
        if jobs.empty() and not backlog:
            return order


def test_shortest_clip_is_transcribed_first() -> None:
    assert _drain(_jobs(100, 10, 50), shortest_first=True) == [2, 3, 1]


def test_synthesis_keeps_its_order() -> None:
    assert _drain(_jobs(100, 10, 50), shortest_first=False) == [1, 2, 3]


def test_shutdown_marker_ends_the_worker() -> None:
    jobs: queue.Queue[Job | None] = queue.Queue()
    jobs.put(None)
    assert _take(jobs, [], True) is None


def test_stt_device_choices() -> None:
    assert stt_candidates(Settings(stt_device="cpu")) == [("cpu", "int8")]
    assert stt_candidates(Settings(stt_device="mps")) == [("mps", "float16"), ("mps", "float32")]
