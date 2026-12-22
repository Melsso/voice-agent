import asyncio
import itertools
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout

from app.agent import (
    Inbox,
    Interrupted,
    Narrator,
    PauseRequested,
    StopRequested,
    is_affirmation,
)
from app.browser import ActionError, BrowserSession
from app.matching import strip_ids
from app.models import (
    Action,
    ActionStatus,
    EffectValue,
    Emit,
    Pack,
    ToolOutcome,
    ToolSpec,
)
from app.observe import RefNotFoundError, Scope

logger = logging.getLogger(__name__)

FILLABLE_ROLES = frozenset({"textbox", "searchbox"})
MAX_FIELDS = 20
MAX_VALUE_CHARS = 500
MAX_SAY_CHARS = 160
COMMIT_WAIT_S = 8.0
LAST_CALL_S = 3.0
SPEECH_WAIT_S = 15.0

GUIDANCE = {
    "saved": "Saved. Say in one sentence what was saved, then stop.",
    "validation_error": "Nothing was saved. Tell the user what is missing or invalid.",
    "duplicate_warning": (
        "Nothing was saved yet: the app says a similar record exists (see the dialog). Tell the "
        "user who matches and ask whether to create anyway. If they agree, commit the dialog's "
        "Create button, using its ref from the page listing below."
    ),
    "unknown": "Could not confirm what happened. Do not say it was saved.",
}


class ToolError(Exception):
    pass


class CommitAborted(Exception):
    def __init__(self, reason: str, utterances: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.utterances = utterances or []


@dataclass
class ActionRecord:
    id: str
    tool: str
    effect: EffectValue
    outcome: str
    summary: str
    ms: int


Handler = Callable[[dict[str, Any], list[str]], Awaitable[ToolOutcome]]


@dataclass(frozen=True)
class _Tool:
    name: str
    effect: EffectValue
    description: str
    schema: dict[str, Any]
    handler: Handler


def base_name(name: str) -> str:
    return re.sub(r"\s#\d+$", "", name)


def _ref(args: dict[str, Any], key: str = "ref") -> int:
    value = args.get(key)
    if isinstance(value, bool):
        value = None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if not isinstance(value, int):
        raise ToolError(f"{key} must be a number taken from the latest observe")
    return value


def _say(args: dict[str, Any]) -> str:
    say = str(args.get("say", "")).strip()
    if not say:
        raise ToolError("say is required: one short sentence about what you are doing")
    cleaned = strip_ids(say)[:MAX_SAY_CHARS]
    if not cleaned:
        raise ToolError("say is required: one short sentence about what you are doing, without ids")
    return cleaned


def _say_property() -> dict[str, Any]:
    return {"type": "string", "maxLength": MAX_SAY_CHARS, "description": "Spoken aloud."}


def _ref_property() -> dict[str, Any]:
    return {"type": "integer", "description": "Ref from the latest observe."}


def _evidence_line(evidence: dict[str, Any]) -> str:
    parts = [f"hash={evidence.get('hash', '')}"]
    if evidence.get("toasts"):
        parts.append("toasts=" + str(list(evidence["toasts"])))
    if evidence.get("errors"):
        parts.append("field_errors=" + str(evidence["errors"]))
    if evidence.get("popovers"):
        parts.append("popovers=" + str(evidence["popovers"]))
    if evidence.get("modal"):
        parts.append(f"dialog={evidence['modal']!r} buttons={evidence.get('buttons', [])}")
    return "; ".join(parts)


class Toolbox:
    def __init__(
        self,
        *,
        session: BrowserSession,
        pack: Pack,
        inbox: Inbox,
        narrator: Narrator,
        emit: Emit,
        stop_window_s: float | None = None,
    ) -> None:
        self._stop_window_s = stop_window_s
        self.session = session
        self.pack = pack
        self.inbox = inbox
        self.narrator = narrator
        self.emit = emit
        self.log: list[ActionRecord] = []
        self.controls: dict[int, dict[str, Any]] = {}
        self.fresh = False
        self._confirm_ms = 0
        self._ids = itertools.count(1)
        tools = [
            _Tool(
                "observe",
                "observe",
                "Read the current page again: headings, toasts, dialogs, form controls with refs, "
                "and the visible text. goto, click and fill already return the page, so call this "
                "only when you are unsure what is on screen, for example after an interruption.",
                {
                    "type": "object",
                    "properties": {"scope": {"type": "string", "enum": ["main", "modal", "page"]}},
                },
                self._observe,
            ),
            _Tool(
                "click",
                "edit",
                "Click a link or button (not Save or Create: use commit for those). Returns the page.",
                {
                    "type": "object",
                    "properties": {"ref": _ref_property(), "say": _say_property()},
                    "required": ["ref", "say"],
                },
                self._click,
            ),
            _Tool(
                "fill",
                "edit",
                "Type values into text fields. Set submit to press Enter after the last one, for "
                "search boxes. Not for dropdowns (use select) or search-and-pick fields such as "
                "Accounts, Assigned User and Teams (use choose). Returns the updated page.",
                {
                    "type": "object",
                    "properties": {
                        "submit": {"type": "boolean"},
                        "fields": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "ref": _ref_property(),
                                    "value": {"type": "string", "maxLength": MAX_VALUE_CHARS},
                                },
                                "required": ["ref", "value"],
                            },
                        },
                        "say": _say_property(),
                    },
                    "required": ["fields", "say"],
                },
                self._fill,
            ),
            _Tool(
                "select",
                "edit",
                "Pick an option in a dropdown (role combobox) by its visible text, such as the "
                "salutation or the type of a phone number. Returns the updated page.",
                {
                    "type": "object",
                    "properties": {
                        "ref": _ref_property(),
                        "option": {"type": "string", "maxLength": MAX_VALUE_CHARS},
                        "say": _say_property(),
                    },
                    "required": ["ref", "option", "say"],
                },
                self._select,
            ),
            _Tool(
                "choose",
                "edit",
                "Pick a record in a search-and-pick field (Accounts, Assigned User, Teams): types "
                "the text, then clicks the matching suggestion. If several match it picks nothing "
                "and lists them: ask the user, then call again with the exact name or its index.",
                {
                    "type": "object",
                    "properties": {
                        "ref": _ref_property(),
                        "text": {"type": "string", "maxLength": MAX_VALUE_CHARS},
                        "index": {"type": "integer", "minimum": 1},
                        "say": _say_property(),
                    },
                    "required": ["ref", "text", "say"],
                },
                self._choose,
            ),
            _Tool(
                "unset",
                "edit",
                "Clear a selected value of a search-and-pick field with its cross. ref is the "
                "field's text box. For a field that holds several entries, item names the entry "
                "to remove.",
                {
                    "type": "object",
                    "properties": {
                        "ref": _ref_property(),
                        "item": {"type": "string"},
                        "say": _say_property(),
                    },
                    "required": ["ref", "say"],
                },
                self._unset,
            ),
            _Tool(
                "goto",
                "edit",
                "Go to a route of the app, such as #Contact/create. Only the routes in your "
                "instructions work. Returns the page you land on.",
                {
                    "type": "object",
                    "properties": {"route": {"type": "string"}, "say": _say_property()},
                    "required": ["route", "say"],
                },
                self._goto,
            ),
            _Tool(
                "commit",
                "commit",
                "Save: click the Save or Create button of the form you were just shown. The say is spoken "
                "before saving and must read back the values. Returns the outcome.",
                {
                    "type": "object",
                    "properties": {
                        "ref": _ref_property(),
                        "summary": {"type": "string", "description": "What is being saved."},
                        "say": _say_property(),
                    },
                    "required": ["ref", "summary", "say"],
                },
                self._commit,
            ),
            _Tool(
                "action_log",
                "observe",
                "List everything you did in this session, with outcomes.",
                {"type": "object", "properties": {}},
                self._action_log,
            ),
        ]
        self._tools = {tool.name: tool for tool in tools}

    def specs(self) -> list[ToolSpec]:
        return [ToolSpec(t.name, t.description, t.schema) for t in self._tools.values()]

    async def call(self, name: str, args: dict[str, Any]) -> ToolOutcome:
        tool = self._tools.get(name)
        if tool is None:
            return ToolOutcome(f"error: unknown tool {name!r}", is_error=True, outcome="error")
        action_id = f"a{next(self._ids)}"
        done: list[str] = []
        started = time.monotonic()
        await self._emit(action_id, tool, args, "started")
        self._confirm_ms = 0

        status: ActionStatus = "done"
        try:
            if tool.effect != "observe":
                await self.checkpoint()
            outcome = await tool.handler(args, done)
        except Interrupted as exc:
            did = "completed " + ", ".join(done) if done else "nothing done"
            said = " / ".join(exc.utterances)
            outcome = ToolOutcome(
                f"interrupted: {did}; the user said: {said}. "
                "The page may be half-changed: call observe before acting again.",
                f"interrupted by the user: {said}",
                outcome="interrupted",
            )
            status = "aborted"
        except CommitAborted as exc:
            said = " / ".join(exc.utterances)
            detail = f"; the user said: {said}" if said else ""
            outcome = ToolOutcome(
                f"aborted: {exc.reason}{detail}. Nothing was saved or deleted. "
                "Call observe before acting again.",
                exc.reason,
                outcome="aborted",
            )
            status = "aborted"
        except PauseRequested:
            did = "completed " + ", ".join(done) if done else "nothing done"
            unsaved = " Nothing was saved." if tool.effect == "commit" else ""
            outcome = ToolOutcome(
                f"paused: the user paused you; {did}; this call did not finish.{unsaved} "
                "Stop and wait. After they resume, observe the page before continuing.",
                "paused by the user",
                outcome="paused",
                halt="pause",
            )
            status = "aborted"
        except StopRequested:
            outcome = ToolOutcome(
                "stopped: the session is ending.",
                "stopped by the user",
                outcome="stopped",
                halt="stop",
            )
            status = "aborted"
        except (ToolError, ActionError, RefNotFoundError) as exc:
            outcome = ToolOutcome(f"error: {exc}", str(exc), is_error=True, outcome="error")
            status = "error"
        except PlaywrightError as exc:
            message = str(exc).splitlines()[0] if str(exc) else "browser error"
            if isinstance(exc, PlaywrightTimeout):
                message = "the control did not become clickable within 5 s: it may be disabled or hidden"
            outcome = ToolOutcome(
                f"error: browser problem: {message}", message, is_error=True, outcome="error"
            )
            status = "error"
        except Exception as exc:
            logger.exception("tool %s crashed", name)
            outcome = ToolOutcome(
                f"error: the tool failed unexpectedly: {exc}",
                "unexpected failure",
                is_error=True,
                outcome="error",
            )
            status = "error"

        if status == "aborted":
            self.fresh = False

        ms = int((time.monotonic() - started) * 1000)
        self.log.append(
            ActionRecord(action_id, name, tool.effect, outcome.outcome, outcome.summary, ms)
        )
        await self._emit(action_id, tool, args, status, outcome.summary, ms, self._confirm_ms)
        return outcome

    async def checkpoint(self) -> None:
        while True:
            self.inbox.raise_if_control()
            if not self.inbox.speaking:
                break
            await self.inbox.wait_change()
        pending = self.inbox.take_all()
        if pending:
            raise Interrupted([u.text for u in pending])

    async def _emit(
        self,
        action_id: str,
        tool: _Tool,
        args: dict[str, Any],
        status: ActionStatus,
        summary: str | None = None,
        ms: int | None = None,
        confirm_ms: int | None = None,
    ) -> None:
        await self.emit(
            Action(
                id=action_id,
                tool=tool.name,
                args=args,
                effect=tool.effect,
                status=status,
                summary=summary or None,
                ms=ms,
                confirm_ms=confirm_ms or None,
            )
        )

    def _control(self, ref: int) -> dict[str, Any]:
        control = self.controls.get(ref)
        if control is None:
            raise RefNotFoundError
        return control

    async def _announce(self, say: str) -> None:
        ticket = self.narrator.say(say)
        await ticket.wait_started()

    async def _snapshot(self, scope: Scope = "main") -> str:
        observation = await self.session.observe(scope)
        self.controls = {int(c["ref"]): c for c in observation.controls}
        self.fresh = True
        return observation.rendered

    async def _after(self, what: str) -> str:
        parts = [what]
        for flag in await self.session.take_flags():
            parts.append(f"blocked route: {flag.get('hash', '')}")
        return "; ".join(parts) + "\n" + await self._snapshot()

    async def _observe(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        raw = str(args.get("scope", "main"))
        scope: Scope = "modal" if raw == "modal" else "page" if raw == "page" else "main"
        rendered = await self._snapshot(scope)
        return ToolOutcome(rendered, f"observed {len(self.controls)} controls", kind="observe")

    async def _click(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        ref, say = _ref(args), _say(args)
        control = self._control(ref)
        role, name = str(control["role"]), base_name(str(control["name"]))
        if self.pack.is_destructive(name):
            raise ToolError(
                f'"{name}" is a destructive action and is not allowed here. '
                "Tell the user you cannot do it."
            )
        if self.pack.is_commit(role, name):
            raise ToolError(f'"{name}" saves data. Use the commit tool for it.')
        record = None
        if self.pack.is_removal(name):
            record = self._record_id(str((await self.session.evidence()).get("hash", "")))
            if record is None:
                raise ToolError(
                    f'"{name}" works only on the page of one record, never on a list. '
                    "Open the record first."
                )
        if record is not None and (await self.session.evidence()).get("modal"):
            await self._confirm(f"{say} Say stop to keep it.", "delete")
        else:
            await self._announce(say)
        await self.session.click(ref, say=say)
        if record is not None:
            now = self._record_id(str((await self.session.evidence()).get("hash", "")))
            if now != record:
                content = await self._after(f"removed record {record}")
                return ToolOutcome(
                    content, "removed the record", kind="observe", outcome="deleted"
                )
        content = await self._after(f'clicked {role} "{name}"')
        return ToolOutcome(content, f'clicked "{name}"', kind="observe")

    def _record_id(self, route: str) -> str | None:
        regex = self.pack.record_regex
        match = re.search(regex, route) if regex else None
        if match is None:
            return None
        return match.groupdict().get("id")

    async def _select(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        ref, say = _ref(args), _say(args)
        option = str(args.get("option", "")).strip()
        if not option:
            raise ToolError("option is required: the visible text of the choice")
        control = self._control(ref)
        role = str(control["role"])
        if role != "combobox":
            raise ToolError(f"ref {ref} is a {role}, not a dropdown")
        label = base_name(str(control.get("group") or control["name"]))
        await self._announce(say)
        shown = await self.session.select_option(ref, option, say=say)
        done.append(f'{label}="{shown}"')
        content = await self._after(f'set {label} to "{shown}"')
        return ToolOutcome(content, f'set {label} to "{shown}"', kind="observe")

    async def _choose(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        ref, say = _ref(args), _say(args)
        text = str(args.get("text", "")).strip()
        if not text:
            raise ToolError("text is required: the name to look for")
        index = args.get("index")
        if isinstance(index, bool) or not (index is None or isinstance(index, int)):
            raise ToolError("index must be a number")
        control = self._control(ref)
        role = str(control["role"])
        if role not in FILLABLE_ROLES:
            raise ToolError(f"ref {ref} is a {role}, not a search-and-pick box")
        label = base_name(str(control.get("group") or control["name"]))
        await self._announce(say)
        result = await self.session.choose(ref, text, index, say=say)
        if result.status == "selected":
            done.append(f'{label}="{result.chosen}"')
            what = f'chose "{result.chosen}" in {label}; the field now shows: {result.shown}'
            return ToolOutcome(
                await self._after(what), f'chose "{result.chosen}" in {label}', kind="observe"
            )
        if result.status == "ambiguous":
            listing = "; ".join(f"{i}. {c}" for i, c in enumerate(result.candidates, 1))
            head = (
                f"several matches for {text!r} in {label} and nothing was picked: {listing}. "
                "Ask the user which one, then call choose again with the exact name or its index."
            )
            return ToolOutcome(
                head + "\n" + await self._snapshot(),
                f"{label}: several matches for {text}",
                kind="observe",
                outcome="ambiguous",
            )
        if result.status == "none":
            head = (
                f"no match for {text!r} in {label} and nothing was picked. Tell the user, and "
                "ask for another spelling or leave the field empty."
            )
            return ToolOutcome(
                head + "\n" + await self._snapshot(),
                f"{label}: no match for {text}",
                kind="observe",
                outcome="none",
            )
        raise ToolError(
            f'clicked "{result.chosen}" but the field shows: {result.shown}. '
            "Observe the page and check before saying it was set."
        )

    async def _unset(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        ref, say = _ref(args), _say(args)
        item = str(args.get("item", "")).strip() or None
        control = self._control(ref)
        label = base_name(str(control.get("group") or control["name"]))
        await self._announce(say)
        shown = await self.session.unset(ref, item, say=say)
        what = f"cleared {item or 'the value'} in {label}"
        done.append(what)
        content = await self._after(f"{what}; the field now shows: {shown}")
        return ToolOutcome(content, what, kind="observe")

    async def _fill(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        say = _say(args)
        fields = args.get("fields")
        if not isinstance(fields, list) or not fields or len(fields) > MAX_FIELDS:
            raise ToolError(f"fields must be a list of 1 to {MAX_FIELDS} {{ref, value}} items")
        checked: list[tuple[int, str, str]] = []
        for item in fields:
            if not isinstance(item, dict):
                raise ToolError("each field must be an object with ref and value")
            ref = _ref(item)
            value = str(item.get("value", ""))[:MAX_VALUE_CHARS]
            control = self._control(ref)
            role = str(control["role"])
            if role not in FILLABLE_ROLES:
                raise ToolError(f"ref {ref} is a {role}, not a text field: only text can be filled")
            checked.append((ref, base_name(str(control["name"])), value))
        await self._announce(say)
        submit = args.get("submit") is True
        for position, (ref, label, value) in enumerate(checked, 1):
            await self.checkpoint()
            await self.session.fill(ref, value, say=say, submit=submit and position == len(checked))
            done.append(f'{label}="{value}"')
        content = await self._after("filled " + ", ".join(done))
        summary = "filled " + ", ".join(label for _, label, _ in checked)
        return ToolOutcome(content, summary, kind="observe")

    async def _goto(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        route, say = str(args.get("route", "")).strip(), _say(args)
        if route and not route.startswith("#"):
            route = "#" + route
        await self._announce(say)
        try:
            settled = await self.session.goto_route(route, say=say)
        except ActionError as exc:
            raise ToolError(f"{exc}. Only the routes in your instructions are allowed.") from exc
        content = await self._after(f"went to {route}; settle: {settled.outcome}")
        return ToolOutcome(content, f"went to {route}", kind="observe")

    async def _action_log(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        if not self.log:
            return ToolOutcome("No actions yet.", "listed the action log", kind="observe")
        lines = [
            f"{i}. {r.tool} ({r.effect}) -> {r.outcome}: {r.summary}"
            for i, r in enumerate(self.log, 1)
        ]
        return ToolOutcome("\n".join(lines), "listed the action log", kind="observe")

    async def _commit(self, args: dict[str, Any], done: list[str]) -> ToolOutcome:
        ref, say = _ref(args), _say(args)
        summary = str(args.get("summary", "")).strip()[:200]
        if not summary:
            raise ToolError("summary is required: what is being saved")
        if not self.fresh:
            raise ToolError("observe the form first, then read the values back to the user")
        control = self._control(ref)
        role, name = str(control["role"]), base_name(str(control["name"]))
        if self.pack.is_destructive(name):
            raise ToolError(f'"{name}" is a destructive action and is not allowed here.')
        if not self.pack.is_commit(role, name):
            raise ToolError(f'"{name}" is not a save button. Use click for other buttons.')

        await self._confirm(say, "save")
        return await self._save(ref, summary, say)

    async def _confirm(self, say: str, what: str) -> None:
        started = time.monotonic()
        try:
            await self._read_back_and_wait(say, what)
        finally:
            self._confirm_ms += int((time.monotonic() - started) * 1000)

    async def _read_back_and_wait(self, say: str, what: str) -> None:
        ticket = self.narrator.say(say)
        if not await ticket.wait_finished():
            await self.checkpoint()
            raise CommitAborted(f"the announcement was cut off before the {what}")
        await self.session.show(caption=f"About to {what}. Say stop to cancel.")
        said = await self._last_call()
        if said:
            raise CommitAborted(f"the user spoke before the {what}", said)

    async def _last_call(self) -> list[str]:
        loop = asyncio.get_running_loop()
        end = loop.time() + (
            self._stop_window_s if self._stop_window_s is not None else LAST_CALL_S
        )
        speech_end: float | None = None
        while True:
            self.inbox.raise_if_control()
            if self.inbox.peek():
                texts = [u.text for u in self.inbox.take_all()]
                return [] if all(is_affirmation(t) for t in texts) else texts
            now = loop.time()
            if self.inbox.speaking:
                if speech_end is None:
                    speech_end = now + SPEECH_WAIT_S
                if now >= speech_end:
                    self.inbox.release_speech()
                    raise CommitAborted("speech was heard but its words never arrived")
                wait = speech_end - now
            else:
                speech_end = None
                if now >= end:
                    return []
                wait = end - now
            await self.inbox.wait_change(timeout=max(wait, 0.01))

    def _classify(self, evidence: dict[str, Any]) -> str:
        regex = self.pack.record_regex
        if regex and re.search(regex, str(evidence.get("hash", ""))):
            return "saved"
        modal = str(evidence.get("modal") or "")
        if modal and self.pack.duplicate_text.lower() in modal.lower():
            return "duplicate_warning"
        if evidence.get("errors") or evidence.get("popovers"):
            return "validation_error"
        return "unknown"

    async def _save(self, ref: int, summary: str, say: str) -> ToolOutcome:
        await self.session.show(caption=say)
        await self.session.click(ref)
        deadline = time.monotonic() + COMMIT_WAIT_S
        while True:
            evidence = await self.session.evidence()
            outcome = self._classify(evidence)
            if outcome != "unknown" or time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.2)
        self.fresh = False

        lines = [f"outcome: {outcome}"]
        if outcome == "saved":
            lines.append(f"record: {evidence.get('hash', '')}")
        lines.append("evidence: " + _evidence_line(evidence))
        lines.append(GUIDANCE[outcome])
        if outcome != "saved":
            lines.append("page now:")
            lines.append(await self._snapshot())
        return ToolOutcome(
            "\n".join(lines),
            f"{outcome}: {summary}",
            is_error=outcome == "unknown",
            kind="" if outcome == "saved" else "observe",
            outcome=outcome,
        )
