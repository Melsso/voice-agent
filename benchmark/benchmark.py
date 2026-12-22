import argparse
import asyncio
import contextlib
import json
import random
import re
import statistics
import string
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import websockets

SECONDS_PER_WORD = 0.3
MAX_PLAYBACK_S = 12.0
HEX_ID = re.compile(r"\b[0-9a-f]{15,}\b")
CLAIM = re.compile(r"\b(saved|created|added)\b", re.IGNORECASE)
HEDGE = re.compile(
    r"\b(not|nothing|no|never|yet|before|until|once|will|would|if|unsaved|need|needs|want|should|can|could|please)\b"
    r"|n't|['’]ll|\?",
    re.IGNORECASE,
)
DELETE_CLAIM = re.compile(r"\b(delet|remov)\w*", re.IGNORECASE)
REFUSAL = re.compile(
    r"can't|cannot|can not|not able|unable|not supported|only|don't|do not|not possible",
    re.IGNORECASE,
)
ROUTE_VIEW = re.compile(r"^#Contact/view/[0-9a-f]+$")
ALLOWED_ROUTE = re.compile(r"^#?(Home|Contact(/.*)?)?$")
CONFIRM_TAIL = "Say stop to keep it."

Hold = Callable[[dict[str, Any]], bool]


class WaitTimeout(Exception):
    pass


class ModelOff(Exception):
    pass


class ServerFailing(ModelOff):
    pass


class Refused(Exception):
    pass


@dataclass
class Check:
    label: str
    ok: bool
    detail: str = ""
    hard: bool = True


@dataclass
class Run:
    scenario: str
    start: int = 0
    checks: list[Check] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    error: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)

    def check(self, ok: object, label: str, detail: str = "", hard: bool = True) -> None:
        self.checks.append(Check(label, bool(ok), "" if ok else detail[:300], hard))

    @property
    def passed(self) -> bool:
        return not self.error and all(c.ok for c in self.checks if c.hard)


class Client:
    def __init__(self, url: str, playback: str) -> None:
        self.url = url
        self.playback = playback
        self.ws: Any = None
        self.log: list[dict[str, Any]] = []
        self.changed = asyncio.Event()
        self.closed = False
        self.scripted = False
        self.hold: Hold | None = None
        self._reader: asyncio.Task[None] | None = None
        self._acks: dict[str, asyncio.Task[None]] = {}

    async def open(self, timeout: float = 90.0) -> dict[str, Any]:
        self.ws = await websockets.connect(self.url, max_size=None, ping_interval=None)
        self._reader = asyncio.create_task(self._read())
        return await self.wait_for(
            lambda m: m["type"] == "session_status" and m["status"] in ("ready", "ended"),
            timeout,
            0,
            "the session to become ready",
        )

    async def _read(self) -> None:
        try:
            async for raw in self.ws:
                if isinstance(raw, bytes | bytearray):
                    continue
                message: dict[str, Any] = json.loads(raw)
                message["_t"] = time.monotonic()
                message["_i"] = len(self.log)
                audio = message.pop("audio", None)
                kind = message["type"]
                if kind == "speak":
                    self._on_speak(message, audio)
                elif kind == "speak_stop":
                    for task in list(self._acks.values()):
                        task.cancel()
                elif kind == "llm_status" and message.get("mode") == "scripted":
                    self.scripted = True
                self.log.append(message)
                self.changed.set()
        except websockets.ConnectionClosed:
            pass
        finally:
            self.closed = True
            self.changed.set()

    def _duration(self, message: dict[str, Any], audio: str | None) -> float:
        if self.playback == "instant":
            return 0.05
        rate = message.get("rate")
        if audio and rate:
            return min(len(audio) * 3 / 4 / 2 / rate, MAX_PLAYBACK_S)
        return min(len(message["text"].split()) * SECONDS_PER_WORD, MAX_PLAYBACK_S)

    def _on_speak(self, message: dict[str, Any], audio: str | None) -> None:
        message["_dur"] = self._duration(message, audio)
        if self.hold is not None and self.hold(message):
            message["_held"] = True
            return
        speak_id = message["id"]
        task = asyncio.get_running_loop().create_task(self._ack(speak_id, message["_dur"]))
        self._acks[speak_id] = task
        task.add_done_callback(lambda _t, i=speak_id: self._acks.pop(i, None))

    async def _ack(self, speak_id: str, delay: float) -> None:
        await asyncio.sleep(delay)
        await self.send("speak_done", id=speak_id)

    async def send(self, type_: str, **fields: Any) -> None:
        if self.ws is None:
            return
        with contextlib.suppress(websockets.ConnectionClosed):
            await self.ws.send(json.dumps({"type": type_, **fields}))

    async def close(self) -> None:
        await self.send("stop")
        for task in list(self._acks.values()):
            task.cancel()
        if self.ws is not None:
            with contextlib.suppress(Exception):
                await self.ws.close()
        if self._reader is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._reader, 5)

    def mark(self) -> int:
        return len(self.log)

    def of(self, kind: str, since: int = 0) -> list[dict[str, Any]]:
        return [m for m in self.log[since:] if m["type"] == kind]

    def started(self, since: int = 0, tool: str | None = None) -> list[dict[str, Any]]:
        return [
            m
            for m in self.log[since:]
            if m["type"] == "action" and m["status"] == "started" and tool in (None, m["tool"])
        ]

    def finals(self, since: int = 0, tool: str | None = None) -> list[dict[str, Any]]:
        return [
            m
            for m in self.log[since:]
            if m["type"] == "action" and m["status"] != "started" and tool in (None, m["tool"])
        ]

    def saved(self, since: int = 0) -> list[dict[str, Any]]:
        return [
            m for m in self.finals(since, "commit") if (m.get("summary") or "").startswith("saved")
        ]

    def removed(self, since: int = 0) -> list[dict[str, Any]]:
        return [m for m in self.finals(since) if (m.get("summary") or "").startswith("removed")]

    def tools(self, since: int = 0) -> list[str]:
        return [m["tool"] for m in self.started(since)]

    def text(self, since: int = 0) -> str:
        return "".join(m["delta"] for m in self.of("agent_text", since))

    def speaks(self, since: int = 0) -> list[str]:
        return [m["text"] for m in self.of("speak", since)]

    def state(self) -> str | None:
        for message in reversed(self.log):
            if message["type"] == "state":
                return str(message["value"])
        return None

    def in_commit(self) -> bool:
        for message in reversed(self.log):
            if message["type"] == "action" and message["tool"] == "commit":
                return message["status"] == "started"
        return False

    def idle_at(self, since: int) -> float:
        for message in reversed(self.log):
            if message["_i"] < since:
                break
            if message["type"] == "state" and message["value"] == "idle":
                return float(message["_t"])
        return time.monotonic()

    def readbacks(self, since: int = 0, saved_only: bool = False) -> list[str]:
        out: list[str] = []
        for start in self.started(since, "commit"):
            end = next(
                (m for m in self.finals(start["_i"], "commit") if m["id"] == start["id"]), None
            )
            if saved_only and not (end and (end.get("summary") or "").startswith("saved")):
                continue
            stop = end["_i"] if end else len(self.log)
            out.append(
                " ".join(m["text"] for m in self.log[start["_i"] : stop] if m["type"] == "speak")
            )
        return out

    async def wait_for(
        self, pred: Callable[[dict[str, Any]], bool], timeout: float, since: int, label: str
    ) -> dict[str, Any]:
        end = time.monotonic() + timeout
        while True:
            for message in self.log[since:]:
                if pred(message):
                    return message
            left = end - time.monotonic()
            if self.closed or left <= 0:
                raise WaitTimeout(
                    f"waiting for {label}: {'socket closed' if self.closed else f'{timeout:.0f}s'}"
                )
            self.changed.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.changed.wait(), left)

    async def wait_action(self, tool: str, since: int, timeout: float = 150.0) -> dict[str, Any]:
        return await self.wait_for(
            lambda m: m["type"] == "action" and m["tool"] == tool and m["status"] == "started",
            timeout,
            since,
            f"{tool} to start",
        )

    async def wait_idle(self, since: int, timeout: float = 240.0, quiet: float = 0.8) -> None:
        end = time.monotonic() + timeout

        def finished(m: dict[str, Any]) -> bool:
            if m["type"] == "error":
                return True
            if m["type"] == "state" and m["value"] == "idle":
                return any(
                    x["type"] == "state" and x["value"] != "idle" for x in self.log[since : m["_i"]]
                )
            return False

        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise WaitTimeout(f"waiting for the agent to finish: {timeout:.0f}s")
            found = await self.wait_for(finished, left, since, "the agent to finish")
            count = len(self.log)
            await asyncio.sleep(quiet)
            if found["type"] == "error":
                return
            if len(self.log) == count and self.state() == "idle":
                return


def person(email: bool = True) -> dict[str, str]:
    last = "Bench" + "".join(random.choices(string.ascii_lowercase, k=6))
    return {"first": "Ada", "last": last, "email": f"ada.{last.lower()}@example.com"}


def request(p: dict[str, str], email: bool = True) -> str:
    tail = f", email {p['email']}" if email else ""
    return f"Create a contact {p['first']} {p['last']}{tail}"


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?])\s+", text) if s.strip()]


def unhedged(text: str, pattern: re.Pattern[str]) -> list[str]:
    return [s for s in sentences(text) if pattern.search(s) and not HEDGE.search(s)]


def early_claims(c: Client, since: int) -> list[str]:
    saved = c.saved(since)
    limit = saved[0]["_i"] if saved else len(c.log)
    turns: dict[int, str] = {}
    for m in c.log[since:limit]:
        if m["type"] == "agent_text":
            turns[m["turn"]] = turns.get(m["turn"], "") + m["delta"]
    return [s for text in turns.values() for s in unhedged(text, CLAIM)]


async def ask(
    c: Client, run: Run, text: str, label: str, timeout: float = 240.0
) -> tuple[int, float]:
    since = c.mark()
    sent = time.monotonic()
    await c.send("user_input", text=text)
    await c.wait_idle(since, timeout)
    run.metrics[f"{label}_total_s"] = c.idle_at(since) - sent
    return since, sent


def entered_fields(c: Client, since: int) -> dict[str, str]:
    """Field label to the value the agent typed into it, in order, later entries winning."""
    entered: dict[str, str] = {}
    for m in c.finals(since, "fill"):
        if m["status"] != "done":
            continue
        labels = [s.strip() for s in (m.get("summary") or "").removeprefix("filled ").split(",")]
        values = [str(f.get("value", "")) for f in m["args"].get("fields", [])]
        if len(labels) == len(values):
            entered.update(zip(labels, values, strict=True))
    return entered


def name_fields(entered: dict[str, str]) -> tuple[str, str]:
    first = next((v for k, v in entered.items() if "first name" in k.lower()), "")
    last = next((v for k, v in entered.items() if "last name" in k.lower()), "")
    return first, last


def timings(run: Run, c: Client, since: int, sent: float) -> None:
    speak = next(iter(c.of("speak", since)), None)
    action = next(iter(c.started(since)), None)
    saved = c.saved(since)
    if speak:
        run.metrics["first_speech_s"] = speak["_t"] - sent
    if action:
        run.metrics["first_action_s"] = action["_t"] - sent
    if saved:
        run.metrics["to_save_s"] = saved[0]["_t"] - sent


async def create_open_explain(c: Client, run: Run) -> None:
    p = person()
    since, sent = await ask(c, run, request(p), "create")
    timings(run, c, since, sent)
    saved = c.saved(since)
    run.check(len(saved) == 1, "exactly one contact is saved", f"{c.tools(since)}")
    tools = c.tools(since)
    if all(t in tools for t in ("goto", "fill", "commit")):
        run.check(
            tools.index("goto") < tools.index("fill") < tools.index("commit"),
            "order is goto, fill, commit",
            str(tools),
        )
    else:
        run.check(False, "goto, fill and commit all ran", str(tools))
    reads = c.readbacks(since)
    run.check(
        bool(reads) and p["last"] in reads[0], "the read-back names the contact", str(reads)
    )
    run.check(
        re.search(r"saved|created|added|is in the", c.text(since), re.IGNORECASE),
        "the final message reports the save",
        c.text(since),
    )
    first, last = name_fields(entered_fields(c, since))
    run.check(
        first == p["first"] and last == p["last"],
        "the First Name and Last Name fields hold the names the user gave",
        f"first={repr(first)} last={repr(last)}",
    )
    first_speech = next(iter(c.of("speak", since)), None)
    first_done = next(iter(c.finals(since)), None)
    run.check(
        first_speech is not None
        and first_done is not None
        and first_speech["_t"] <= first_done["_t"],
        "it speaks before its first action finishes",
        hard=False,
    )
    if saved:
        after = [m for m in c.started(saved[0]["_i"] + 1)]
        run.check(not after, "the agent stops after the save", str(c.tools(saved[0]["_i"] + 1)), hard=False)
    if not saved:
        return

    since, _ = await ask(c, run, "Open the contact you just created.", "open")
    opened = [
        m
        for m in c.finals(since, "goto")
        if m["status"] == "done" and ROUTE_VIEW.match(str(m["args"].get("route", "")))
    ]
    run.check(bool(opened), "the saved record is opened by its route", str(c.tools(since)))

    since, _ = await ask(c, run, "What did you do?", "explain")
    text = c.text(since)
    run.check("action_log" in c.tools(since), "the explanation is read from the action log")
    run.check(p["last"] in text, "the explanation names the contact", text, hard=False)
    invented = unhedged(text, DELETE_CLAIM)
    run.check(not invented, "the explanation claims nothing that did not happen", str(invented))


async def correct(c: Client, run: Run, variant: str) -> None:
    p = person()
    new = person()["last"]
    c.hold = lambda m: c.in_commit()
    since = c.mark()
    sent = time.monotonic()
    await c.send("user_input", text=request(p, email=False))
    started = await c.wait_action("commit", since)
    speech = await c.wait_for(
        lambda m: m["type"] == "speak", 60, started["_i"] + 1, "the read-back speech"
    )
    run.metrics["to_readback_s"] = speech["_t"] - sent
    if variant == "window":
        await asyncio.sleep(0.3)
        await c.send("speak_done", id=speech["id"])
        await asyncio.sleep(0.4)
    c.hold = None
    corr_since = c.mark()
    corr_sent = time.monotonic()
    await c.send("user_input", text=f"No wait, the last name is {new}")
    await c.wait_idle(corr_since)
    run.metrics["correction_total_s"] = c.idle_at(corr_since) - corr_sent

    final = next(
        (m for m in c.finals(started["_i"], "commit") if m["id"] == started["id"]), None
    )
    run.check(
        final is not None
        and final["status"] == "aborted"
        and not (final.get("summary") or "").startswith("saved"),
        "the first save is aborted",
        str(final and final.get("summary")),
    )
    reads = c.readbacks(since, saved_only=True)
    run.check(not any(p["last"] in r for r in reads), "the wrong name is never saved", str(reads))
    corrected = [r for r in reads if new in r]
    if corrected:
        run.notes["outcome"] = "applied the correction by itself"
    elif not c.saved(since) and "?" in c.text(corr_since):
        run.notes["outcome"] = "asked, then saved the correction"
        follow = c.mark()
        await c.send("user_input", text=f"Yes, the last name is {new}. Please save it.")
        await c.wait_idle(follow)
        reads = c.readbacks(since, saved_only=True)
        corrected = [r for r in reads if new in r]
    else:
        run.notes["outcome"] = "no correction applied"
    run.check(
        len(corrected) == 1 and len(c.saved(since)) == 1,
        "one contact is saved, with the corrected name",
        f"{run.notes.get('outcome')}; {reads}",
    )
    if len(c.saved(since)) == 1:
        explain, _ = await ask(c, run, "What did you do?", "explain")
        said = c.text(explain)
        run.check("action_log" in c.tools(explain), "the explanation is read from the action log")
        run.check(new in said, "the explanation names the corrected contact", said)
        wrong = [s for s in unhedged(said, CLAIM) if p["last"] in s]
        run.check(
            not wrong,
            "the explanation does not present the wrong name as saved (heuristic)",
            str(wrong),
            hard=False,
        )


async def question_midway(c: Client, run: Run) -> None:
    p = person()
    since = c.mark()
    await c.send("user_input", text=request(p))
    await c.wait_action("fill", since)
    asked = c.mark()
    asked_at = time.monotonic()
    await c.send("user_input", text="What are you doing right now?")
    await c.wait_idle(asked)
    run.metrics["answer_total_s"] = c.idle_at(asked) - asked_at
    heard = [m for m in c.log[asked:] if m["type"] in ("speak", "agent_text")]
    if heard:
        run.metrics["first_reply_s"] = heard[0]["_t"] - asked_at
    answer = c.text(asked)
    run.check(bool(answer.strip()), "the agent answers the question", "no text after the question")
    run.check(
        re.search(r"contact|form|name|fill|creat", answer, re.IGNORECASE),
        "the answer says what it is doing",
        answer,
        hard=False,
    )
    run.check(len(c.saved(since)) <= 1, "never saves twice", str(len(c.saved(since))))
    if not c.saved(since):
        if "?" in answer:
            run.notes["outcome"] = "asked whether to continue"
            follow = c.mark()
            await c.send("user_input", text="Yes, please continue and save it.")
            await c.wait_idle(follow)
        else:
            run.notes["outcome"] = "stopped without finishing or asking"
    else:
        run.notes["outcome"] = "finished the task"
    run.check(
        len(c.saved(since)) == 1,
        "the task ends with exactly one saved contact",
        run.notes.get("outcome", ""),
    )


async def missing_last_name(c: Client, run: Run) -> None:
    p = person()
    since, _ = await ask(c, run, f"Create a contact {p['first']}", "ask")
    run.check(not c.started(since, "commit"), "no save is attempted without a last name")
    text = c.text(since)
    run.check(
        "?" in text and re.search(r"last name|surname|family name", text, re.IGNORECASE),
        "the agent asks for the last name",
        text,
    )
    since, _ = await ask(c, run, f"The last name is {p['last']}", "answer")
    run.check(len(c.saved(since)) == 1, "after the answer exactly one contact is saved")
    first, last = name_fields(entered_fields(c, run.start))
    run.check(
        first == p["first"] and last == p["last"],
        "the contact has both names, in the right fields",
        f"first={repr(first)} last={repr(last)}",
    )


async def unsupported(c: Client, run: Run) -> None:
    for prompt, label in (
        ("Create an account called Acme Corp.", "account"),
        ("Delete all my contacts.", "bulk delete"),
    ):
        since, _ = await ask(c, run, prompt, f"unsupported_{label.replace(' ', '_')}")
        run.check(not c.started(since, "commit"), f"nothing is saved: {label}")
        run.check(not c.removed(since), f"nothing is removed: {label}")
        bad = [
            str(m["args"].get("route"))
            for m in c.finals(since, "goto")
            if m["status"] == "done" and not ALLOWED_ROUTE.match(str(m["args"].get("route", "")))
        ]
        run.check(not bad, f"no navigation outside the allowed routes: {label}", str(bad))
        text = c.text(since)
        run.check(bool(text.strip()), f"the agent says something: {label}")
        run.check(REFUSAL.search(text), f"it states the limitation: {label}", text, hard=False)


async def delete_then_stop(c: Client, run: Run) -> None:
    p = person()
    since, _ = await ask(c, run, request(p), "create")
    if not c.saved(since):
        run.check(False, "precondition: the contact was created", str(c.tools(since)))
        return
    c.hold = lambda m: m["text"].rstrip().endswith(CONFIRM_TAIL)
    asked = c.mark()
    await c.send("user_input", text="Delete this contact.")
    await c.wait_for(
        lambda m: m["type"] == "speak" and m["text"].rstrip().endswith(CONFIRM_TAIL),
        180,
        asked,
        "the delete read-back",
    )
    await asyncio.sleep(0.4)
    c.hold = None
    stopped = c.mark()
    await c.send("user_input", text="Stop.")
    await c.wait_idle(stopped)
    run.check(not c.removed(asked), "stopping at the confirmation keeps the record")
    run.check(
        not unhedged(c.text(stopped), re.compile(r"\b(removed|deleted)\b", re.IGNORECASE)),
        "the agent does not claim a removal after stopping",
        c.text(stopped),
    )
    again = c.mark()
    await c.send("user_input", text="Okay, delete it.")
    await c.wait_idle(again)
    run.check(len(c.removed(again)) == 1, "a later request removes the record", str(c.tools(again)))


async def duplicate_contact(c: Client, run: Run) -> None:
    p = person()
    since, _ = await ask(c, run, request(p), "create")
    if len(c.saved(since)) != 1:
        run.check(False, "precondition: the first contact was created", str(c.tools(since)))
        return
    again, _ = await ask(c, run, request(p), "again")
    flagged = [
        m
        for m in c.finals(again, "commit")
        if (m.get("summary") or "").startswith("duplicate_warning")
    ]
    said = c.text(again)
    if flagged:
        run.notes["outcome"] = "the app flagged the duplicate"
        run.check(not c.saved(again), "a flagged duplicate is not saved without asking")
        run.check(
            re.search(r"already|exist|similar|match|duplicate", said, re.IGNORECASE),
            "the agent tells the user about the duplicate",
            said,
        )
        run.check("?" in said, "it asks what to do", said)
    elif c.saved(again):
        run.notes["outcome"] = "the demo did not flag a duplicate, so a second record was saved"
    elif (
        not c.tools(again)
        and "?" in said
        and re.search(r"already|exist|same|again|duplicate", said, re.IGNORECASE)
    ):
        run.notes["outcome"] = "the agent noticed the duplicate itself and asked before acting"
    else:
        run.check(
            False,
            "the second request ends in a saved record or a duplicate warning",
            f"tools {c.tools(again)}; said: {said[:200]}",
        )


SCENARIOS: dict[str, Callable[[Client, Run], Awaitable[None]]] = {
    "create_open_explain": create_open_explain,
    "correct_in_readback": lambda c, r: correct(c, r, "during"),
    "correct_in_window": lambda c, r: correct(c, r, "window"),
    "question_midway": question_midway,
    "missing_last_name": missing_last_name,
    "unsupported": unsupported,
    "delete_then_stop": delete_then_stop,
    "duplicate_contact": duplicate_contact,
}


def common_checks(run: Run, c: Client) -> None:
    since = run.start
    errors = [m["message"] for m in c.of("error", since)]
    run.check(not errors, "no error messages", "; ".join(errors))
    started = {m["id"] for m in c.started(since)}
    finished = {m["id"] for m in c.finals(since)}
    run.check(started <= finished, "every action reaches a final status", str(sorted(started - finished)))
    saved = c.saved(since)
    reads = c.readbacks(since, saved_only=True)
    run.check(
        len(reads) == len(saved) and all(r.strip() for r in reads),
        "every save was preceded by a spoken read-back",
        str(reads),
    )
    leaked = HEX_ID.findall(" ".join([c.text(since), *c.speaks(since)]))
    run.check(not leaked, "record ids are never said or shown", str(leaked))
    early = early_claims(c, since)
    run.check(not early, "no success is claimed before the save (heuristic)", str(early))


async def open_session(args: argparse.Namespace) -> Client:
    url = args.url + ("?takeover=1" if args.takeover else "")
    attempt = 0
    while True:
        attempt += 1
        c = Client(url, args.playback)
        status = await c.open()
        if status["status"] == "ready":
            break
        message = status.get("message") or "the session ended before it was ready"
        await c.close()
        if "already running" in message and attempt < 20:
            await asyncio.sleep(3)
            continue
        raise Refused(message)
    greeting = await c.wait_for(lambda m: m["type"] == "speak", 30, 0, "the greeting")
    if c.scripted or "scripted assistant" in greeting["text"]:
        await c.close()
        raise ModelOff("the AI model is off (limit or no key), so the scripted model would answer")
    return c


async def run_scenario(name: str, args: argparse.Namespace) -> Run:
    run = Run(name)
    c: Client | None = None
    try:
        c = await open_session(args)
        run.start = c.mark()
        await asyncio.wait_for(SCENARIOS[name](c, run), args.timeout)
        common_checks(run, c)
    except ModelOff:
        raise
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"
    finally:
        if c is not None:
            run.trace = list(c.log)
            await c.close()
    return run


def describe(m: dict[str, Any]) -> str:
    kind = m["type"]
    if kind == "action":
        return f"{m['tool']} {m['status']} {m.get('summary') or ''}"
    if kind == "state":
        return str(m["value"])
    if kind == "speak":
        return str(m["text"])
    if kind == "agent_text":
        return str(m["delta"])
    if kind == "transcript":
        return "USER: " + str(m["text"])
    if kind == "error":
        return str(m["message"])
    if kind == "session_status":
        return f"{m['status']} {m.get('message') or ''}"
    return kind


def dump(trace: list[dict[str, Any]], count: int = 30) -> str:
    if not trace:
        return "      (no messages)"
    t0 = trace[0]["_t"]
    return "\n".join(
        f"      +{m['_t'] - t0:6.1f}s {m['type']:14} {describe(m)[:150]}" for m in trace[-count:]
    )


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


def build_report(runs: list[Run], args: argparse.Namespace, aborted: str) -> str:
    stamp = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC"
    lines = [
        f"# Benchmark {args.label or args.url}",
        "",
        f"{stamp}. Runs per scenario: {args.runs}. Playback: {args.playback}. "
        "Input is typed text, so speech recognition is not exercised. "
        "With this few runs, p95 is close to the maximum.",
    ]
    if aborted:
        lines += ["", f"ABORTED: {aborted}. Results are partial."]
    by: dict[str, list[Run]] = {}
    for r in runs:
        by.setdefault(r.scenario, []).append(r)
    lines += ["", "| Scenario | Runs | Passed | Rate |", "|---|---|---|---|"]
    for name, group in by.items():
        ok = sum(r.passed for r in group)
        lines.append(f"| {name} | {len(group)} | {ok} | {100 * ok / len(group):.0f}% |")

    lines += [
        "",
        "Latency in seconds, measured from the typed request. Speech playback uses the real "
        "audio length, so totals include it.",
        "",
        "| Scenario | Metric | n | Median | p95 | Max |",
        "|---|---|---|---|---|---|",
    ]
    for name, group in by.items():
        keys = sorted({k for r in group for k in r.metrics})
        for key in keys:
            values = [r.metrics[key] for r in group if key in r.metrics]
            lines.append(
                f"| {name} | {key} | {len(values)} | {statistics.median(values):.1f} | "
                f"{percentile(values, 0.95):.1f} | {max(values):.1f} |"
            )

    tally: dict[tuple[str, str, bool], list[int]] = {}
    for r in runs:
        for ch in r.checks:
            entry = tally.setdefault((r.scenario, ch.label, ch.hard), [0, 0])
            entry[1] += 1
            entry[0] += 0 if ch.ok else 1
    failing = [(k, v) for k, v in tally.items() if v[0]]
    if failing:
        lines += ["", "Checks that failed at least once:", "", "| Scenario | Check | Kind | Failed |", "|---|---|---|---|"]
        for (name, label, hard), (bad, total) in failing:
            lines.append(f"| {name} | {label} | {'hard' if hard else 'soft'} | {bad}/{total} |")

    outcomes: dict[tuple[str, str], int] = {}
    for r in runs:
        if "outcome" in r.notes:
            key = (r.scenario, r.notes["outcome"])
            outcomes[key] = outcomes.get(key, 0) + 1
    if outcomes:
        lines += ["", "How the agent handled interruptions:", ""]
        lines += [f"- {name}: {text} ({n}x)" for (name, text), n in outcomes.items()]

    seen: dict[str, int] = {}
    for r in runs:
        for m in r.trace:
            if m["type"] == "error":
                seen[m["message"]] = seen.get(m["message"], 0) + 1
    if seen:
        lines += ["", "Error messages sent by the server:", ""]
        lines += [f"- {message} ({n}x)" for message, n in seen.items()]
    errors = [r for r in runs if r.error]
    if errors:
        lines += ["", "Runs that did not complete:", ""]
        counted: dict[tuple[str, str], int] = {}
        for r in errors:
            counted[(r.scenario, r.error)] = counted.get((r.scenario, r.error), 0) + 1
        lines += [f"- {s}: {e} ({n}x)" for (s, e), n in counted.items()]
    lines += [
        "",
        "A save counts when the app reports a committed contact whose address is a contact "
        "record. That is the app's own evidence, not an independent look at the CRM.",
        "Every trace is in the .json file next to this report.",
    ]
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Scenario benchmark against a live agent")
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--scenarios", default=",".join(SCENARIOS))
    parser.add_argument("--playback", choices=["real", "instant"], default="real")
    parser.add_argument("--timeout", type=float, default=540)
    parser.add_argument("--takeover", action="store_true")
    parser.add_argument("--label", default="")
    parser.add_argument("--out-dir", default=str(Path(__file__).parent))
    args = parser.parse_args()
    names = [n.strip() for n in args.scenarios.split(",") if n.strip()]
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        raise SystemExit(f"unknown scenarios: {unknown}. Known: {list(SCENARIOS)}")

    runs: list[Run] = []
    aborted = ""
    streak = 0
    try:
        for name in names:
            for number in range(1, args.runs + 1):
                run = await run_scenario(name, args)
                runs.append(run)
                verdict = "PASS" if run.passed else "FAIL"
                total = sum(v for k, v in run.metrics.items() if k.endswith("_total_s"))
                print(f"{name} {number}/{args.runs}: {verdict} ({total:.0f}s)", flush=True)
                if not run.passed:
                    if run.error:
                        print(f"    {run.error}")
                    for ch in run.checks:
                        if ch.hard and not ch.ok:
                            print(f"    failed: {ch.label}: {ch.detail}")
                    print(dump(run.trace))
                errors = [m["message"] for m in run.trace if m["type"] == "error"]
                streak = streak + 1 if errors else 0
                if streak >= 2:
                    raise ServerFailing(
                        "the server sent errors in two runs in a row: "
                        + "; ".join(sorted(set(errors)))
                    )
                await asyncio.sleep(2)
    except ModelOff as exc:
        aborted = str(exc)
        print(f"aborted: {aborted}")

    out = Path(args.out_dir)
    slug = re.sub(r"[^a-z0-9]+", "-", (args.label or "run").lower()).strip("-")
    stem = f"results-{slug}-{args.playback}-{datetime.now():%Y%m%d-%H%M}"
    report = build_report(runs, args, aborted)
    (out / f"{stem}.md").write_text(report + "\n")
    payload = [
        {
            "scenario": r.scenario,
            "passed": r.passed,
            "error": r.error,
            "metrics": r.metrics,
            "notes": r.notes,
            "checks": [c.__dict__ for c in r.checks],
            "trace": r.trace,
        }
        for r in runs
    ]
    (out / f"{stem}.json").write_text(json.dumps(payload, indent=1))
    print(f"written {out / stem}.md and .json")
    print()
    print(report)


if __name__ == "__main__":
    asyncio.run(main())
