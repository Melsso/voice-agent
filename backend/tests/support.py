import asyncio
import io
import sys
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar, cast

from app.agent import Inbox, Narrator
from app.browser import ActionError, BrowserSession, ChooseResult, SettleResult
from app.models import Pack, ServerMessage, Speak
from app.observe import Observation, render
from app.tools import Toolbox

T = TypeVar("T")

PACK = Pack(
    name="test",
    start_url="http://app.test/",
    allowed_hosts=["app.test"],
    routes=[r"^#Contact/create$", r"^#Contact/view/[0-9a-f]+$"],
    record_regex=r"^#(?P<entity>Contact)/view/(?P<id>[0-9a-f]+)$",
)

FORM = [
    {"ref": 1, "role": "textbox", "name": "First Name"},
    {"ref": 2, "role": "textbox", "name": "Last Name"},
    {"ref": 3, "role": "textbox", "name": "Email"},
    {"ref": 4, "role": "button", "name": "Save"},
    {"ref": 5, "role": "button", "name": "Cancel"},
    {"ref": 6, "role": "button", "name": "Remove"},
    {"ref": 7, "role": "link", "name": "Contacts"},
    {"ref": 8, "role": "combobox", "name": "Salutation", "options": ["", "Mr.", "Ms.", "Dr."]},
    {"ref": 9, "role": "textbox", "name": "Search for an account", "group": "Accounts"},
]


def run(coroutine: Coroutine[Any, Any, T], timeout: float = 20.0) -> T:
    async def guarded() -> T:
        task = asyncio.ensure_future(coroutine)
        done, _ = await asyncio.wait({task}, timeout=timeout)
        if not done:
            report = io.StringIO()
            for other in asyncio.all_tasks() - {asyncio.current_task()}:
                other.print_stack(file=report)
            print("test timed out, task stacks:\n" + report.getvalue(), file=sys.stderr)
            task.cancel()
            raise AssertionError("test timed out")
        return task.result()

    return asyncio.run(guarded())


class Recorder:
    def __init__(self, auto_ack: bool = True) -> None:
        self.messages: list[ServerMessage] = []
        self.narrator: Narrator | None = None
        self.auto_ack = auto_ack

    async def __call__(self, message: ServerMessage) -> None:
        self.messages.append(message)
        if isinstance(message, Speak) and self.narrator is not None and self.auto_ack:
            asyncio.get_running_loop().call_soon(self.narrator.done, message.id)

    def of(self, kind: type[Any]) -> list[Any]:
        return [m for m in self.messages if isinstance(m, kind)]


class FakeSession:
    def __init__(
        self,
        controls: list[dict[str, Any]] | None = None,
        evidence: dict[str, Any] | None = None,
        blocked: tuple[str, ...] = (),
    ) -> None:
        self.controls = controls if controls is not None else FORM
        self.evidence_value: dict[str, Any] = evidence or {"hash": "#Contact/create"}
        self.blocked = blocked
        self.after_click: dict[str, Any] | None = None
        self.choice = ChooseResult("selected", "Acme", "Accounts Acme")
        self.calls: list[tuple[Any, ...]] = []

    async def observe(self, scope: str = "main") -> Observation:
        data = {"title": "Create Contact", "url": "#Contact/create", "controls": self.controls}
        return Observation(data=data, rendered=render(data))

    async def click(self, ref: int, say: str | None = None) -> SettleResult:
        self.calls.append(("click", ref))
        if self.after_click is not None:
            self.evidence_value = self.after_click
        return SettleResult("quiet", 1)

    async def fill(
        self, ref: int, value: str, say: str | None = None, submit: bool = False
    ) -> SettleResult:
        self.calls.append(("fill", ref, value))
        if submit:
            self.calls.append(("submit", ref))
        return SettleResult("quiet", 1)

    async def select_option(self, ref: int, option: str, say: str | None = None) -> str:
        self.calls.append(("select", ref, option))
        return option

    async def choose(
        self, ref: int, text: str, index: int | None = None, say: str | None = None
    ) -> ChooseResult:
        self.calls.append(("choose", ref, text, index))
        return self.choice

    async def unset(self, ref: int, item: str | None = None, say: str | None = None) -> str:
        self.calls.append(("unset", ref, item))
        return "now empty"

    async def goto_route(self, route: str, say: str | None = None) -> SettleResult:
        self.calls.append(("goto", route))
        if route in self.blocked:
            raise ActionError("that route is not allowed")
        return SettleResult("quiet", 1)

    async def take_flags(self) -> list[dict[str, Any]]:
        return []

    async def show(self, *, box: Any = None, caption: str | None = None) -> None:
        self.calls.append(("show", caption))

    async def evidence(self) -> dict[str, Any]:
        return self.evidence_value


class Harness:
    def __init__(self, session: FakeSession | None = None, auto_ack: bool = True) -> None:
        self.recorder = Recorder(auto_ack)
        self.inbox = Inbox(hold_timeout_s=0.2)
        self.narrator = Narrator(self.recorder)
        self.recorder.narrator = self.narrator
        self.session = session or FakeSession()
        self.toolbox = Toolbox(
            session=cast(BrowserSession, self.session),
            pack=PACK,
            inbox=self.inbox,
            narrator=self.narrator,
            emit=self.recorder,
        )

    async def close(self) -> None:
        await self.narrator.close()


async def wait_until(condition: Callable[[], bool], timeout: float = 3.0) -> None:
    end = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.01)


async def settled(awaitable: Awaitable[T], timeout: float = 3.0) -> T:
    return await asyncio.wait_for(awaitable, timeout)
