import asyncio
import base64
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    CDPSession,
    Dialog,
    FloatRect,
    Page,
    Playwright,
    Request,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

from app.matching import first_line, normalize, pick_candidate, pick_option
from app.models import Pack, Settings
from app.observe import Observation, RefNotFoundError, Scope, locate_ref, observe

logger = logging.getLogger(__name__)

TRACKED_TYPES = frozenset({"xhr", "fetch", "document"})
MAX_LEAD_MS = 400
MAX_CAPTION_CHARS = 90

EVIDENCE_JS = r"""
(s) => {
  const clean = (t) => (t || '').replace(/[-]/g, '').replace(/\s+/g, ' ').trim();
  const q = (sel) => Array.from(document.querySelectorAll(sel)).filter((e) => e.getClientRects().length);
  const modal = q(s.modal)[0];
  return {
    hash: location.hash,
    errors: q(s.fieldError).map((e) => e.getAttribute('data-name') || clean(e.className)),
    popovers: q(s.popover).map((p) => clean(p.innerText)).filter(Boolean),
    toasts: q(s.toast).map((t) => clean(t.innerText)).filter(Boolean),
    modal: modal ? clean(modal.innerText).slice(0, 400) : null,
    buttons: modal
      ? Array.from(modal.querySelectorAll('button')).map((b) => clean(b.innerText)).filter(Boolean)
      : [],
  };
}
"""

FIELD_TEXT_JS = r"""
(el) => {
  const cell = el.closest('.cell, .form-group') || el.parentElement;
  const values = Array.from(cell.querySelectorAll('input, textarea, select'))
    .map((i) => i.value || '')
    .join(' ');
  return ((cell.innerText || '') + ' ' + values).replace(/\s+/g, ' ').trim().slice(0, 300);
}
"""

OPTIONS_JS = r"""
(el) => el.tagName === 'SELECT'
  ? Array.from(el.options).map((o) => (o.text || '').trim())
  : null
"""

SELECTED_JS = r"""
(el) => {
  const o = el.options[el.selectedIndex];
  return o ? (o.text || '').trim() : '';
}
"""

MARK_CLEAR_JS = r"""
(el, opts) => {
  const cell = el.closest('.cell, .form-group');
  if (!cell) return false;
  const found = Array.from(cell.querySelectorAll(opts.selector)).filter(
    (c) => c.getClientRects().length,
  );
  const want = (opts.item || '').toLowerCase();
  let target = null;
  for (const c of found) {
    if (!want) {
      target = c;
      break;
    }
    let row = c.parentElement;
    while (row && row !== cell && !(row.innerText || '').trim()) row = row.parentElement;
    if (row && (row.innerText || '').toLowerCase().includes(want)) {
      target = c;
      break;
    }
  }
  if (!target) return false;
  target.setAttribute('data-agent-clear', '1');
  return true;
}
"""

OVERLAY_JS = r"""
(() => {
  if (window.top !== window || window.__agent) return;
  const CFG = /*CFG*/null;
  const allowed = CFG.routes.map((p) => new RegExp(p));
  const routeOk = (h) => allowed.some((re) => re.test(h));

  const flags = [];
  let lastGood = '';
  if (!routeOk(location.hash)) {
    flags.push({ kind: 'blocked_route', hash: location.hash });
    history.replaceState(null, '', location.pathname + location.search);
  } else {
    lastGood = location.hash;
  }
  window.addEventListener('hashchange', () => {
    if (routeOk(location.hash)) {
      lastGood = location.hash;
      return;
    }
    flags.push({ kind: 'blocked_route', hash: location.hash });
    location.hash = lastGood;
  });

  let lastMutation = performance.now();
  const watch = new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === 'attributes' && r.attributeName === 'data-aref') continue;
      lastMutation = performance.now();
      return;
    }
  });
  watch.observe(document, {
    subtree: true,
    childList: true,
    attributes: true,
    characterData: true,
  });

  const host = document.createElement('div');
  host.style.cssText = 'all:initial;position:fixed;inset:0;z-index:2147483647;pointer-events:none;';
  const root = host.attachShadow({ mode: 'closed' });
  root.innerHTML = `
    <style>
      * { pointer-events: none; box-sizing: border-box; }
      .cursor { position: fixed; left: 0; top: 0; width: 22px; height: 22px; opacity: 0;
        transition: transform 250ms cubic-bezier(.2,.8,.2,1), opacity 150ms; }
      .ring { position: fixed; border: 3px solid #f97316; border-radius: 6px; opacity: 0;
        box-shadow: 0 0 0 4px rgba(249,115,22,.25); transition: opacity 150ms; }
      .caption { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%);
        max-width: 80%; padding: 8px 14px; border-radius: 999px; background: rgba(17,24,39,.92);
        color: #fff; font: 14px/1.3 system-ui, sans-serif; opacity: 0; transition: opacity 150ms; }
      .on { opacity: 1; }
    </style>
    <svg class="cursor" viewBox="0 0 22 22"><path d="M3 2l15 8-6.5 1.8L8.5 18z"
      fill="#f97316" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg>
    <div class="ring"></div>
    <div class="caption"></div>`;
  const cursor = root.querySelector('.cursor');
  const ring = root.querySelector('.ring');
  const caption = root.querySelector('.caption');
  let ringTimer = 0;

  const attach = () => {
    if (host.isConnected || !document.documentElement) return;
    document.documentElement.appendChild(host);
  };
  attach();
  document.addEventListener('DOMContentLoaded', attach);

  const api = {
    show(a) {
      attach();
      if (typeof a.x === 'number') {
        cursor.style.transform = `translate(${a.x}px, ${a.y}px)`;
        cursor.classList.add('on');
      }
      if (a.rect) {
        Object.assign(ring.style, {
          left: a.rect.x - 4 + 'px', top: a.rect.y - 4 + 'px',
          width: a.rect.width + 8 + 'px', height: a.rect.height + 8 + 'px',
        });
        ring.classList.add('on');
        clearTimeout(ringTimer);
        ringTimer = setTimeout(() => ring.classList.remove('on'), 600);
      }
      if (typeof a.caption === 'string') {
        caption.textContent = a.caption.slice(0, 90);
        caption.classList.toggle('on', a.caption.length > 0);
      }
    },
    clearCaption() { caption.classList.remove('on'); },
    hide() {
      clearTimeout(ringTimer);
      [cursor, ring, caption].forEach((e) => e.classList.remove('on'));
    },
    quietMs: () => performance.now() - lastMutation,
    touch: () => { lastMutation = performance.now(); },
    takeFlags: () => flags.splice(0, flags.length),
    nextRef: (() => { let n = 0; return () => ++n; })(),
  };
  Object.defineProperty(window, '__agent', { value: Object.freeze(api), enumerable: false });
})();
"""


class ActionError(Exception):
    pass


class RouteBlockedError(ActionError):
    pass


@dataclass(frozen=True)
class ChooseResult:
    status: str
    chosen: str = ""
    shown: str = ""
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class SettleResult:
    outcome: str
    ms: int


class Screencast:
    def __init__(self, cdp: CDPSession, quality: int, size: tuple[int, int]) -> None:
        self._cdp = cdp
        self._quality = quality
        self._size = size
        self._latest: bytes | None = None
        self._seq = 0
        self._new = asyncio.Event()
        self._running = False

    async def start(self) -> None:
        self._running = True
        self._cdp.on("Page.screencastFrame", self._on_frame)
        await self._cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": self._quality,
                "maxWidth": self._size[0],
                "maxHeight": self._size[1],
                "everyNthFrame": 1,
            },
        )

    async def stop(self) -> None:
        self._running = False
        with contextlib.suppress(PlaywrightError):
            await self._cdp.send("Page.stopScreencast")

    async def _on_frame(self, params: dict[str, Any]) -> None:
        try:
            await self._cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except PlaywrightError:
            return
        if not self._running:
            return
        self._latest = base64.b64decode(params["data"])
        self._seq += 1
        self._new.set()

    async def frames(self, max_fps: int) -> AsyncIterator[bytes]:
        interval = 1.0 / max(1, max_fps)
        seen = 0
        while self._running:
            await self._new.wait()
            self._new.clear()
            if self._latest is not None and self._seq != seen:
                seen = self._seq
                yield self._latest
            await asyncio.sleep(interval)


class BrowserSession:
    def __init__(
        self,
        pack: Pack,
        settings: Settings,
        context: BrowserContext,
        page: Page,
    ) -> None:
        self.pack = pack
        self.settings = settings
        self.context = context
        self.page = page
        self.screencast: Screencast | None = None
        self._inflight: set[Request] = set()
        page.on("request", self._on_request)
        page.on("requestfinished", self._on_done)
        page.on("requestfailed", self._on_done)
        page.on("dialog", self._on_dialog)
        context.on("page", self._on_new_page)

    def _on_request(self, request: Request) -> None:
        if request.resource_type in TRACKED_TYPES:
            self._inflight.add(request)

    def _on_done(self, request: Request) -> None:
        self._inflight.discard(request)

    async def _on_dialog(self, dialog: Dialog) -> None:
        with contextlib.suppress(PlaywrightError):
            await dialog.dismiss()

    async def _on_new_page(self, page: Page) -> None:
        if page is self.page:
            return
        logger.warning("closing unexpected page %s", page.url)
        with contextlib.suppress(PlaywrightError):
            await page.close()

    async def close(self) -> None:
        if self.screencast is not None:
            await self.screencast.stop()
        with contextlib.suppress(PlaywrightError):
            await self.context.close()

    async def start_screencast(self) -> Screencast:
        if self.screencast is None:
            cdp = await self.context.new_cdp_session(self.page)
            self.screencast = Screencast(cdp, self.settings.screencast_quality, self.pack.viewport)
            await self.screencast.start()
        return self.screencast

    async def settle(self, timeout_s: float | None = None) -> SettleResult:
        timeout = timeout_s if timeout_s is not None else self.settings.settle_timeout_s
        quiet_needed = float(self.settings.settle_quiet_ms)
        loop = asyncio.get_running_loop()
        started = loop.time()
        with contextlib.suppress(PlaywrightError):
            await self.page.evaluate("window.__agent.touch()")
        while True:
            inflight = len(self._inflight)
            quiet = -1.0
            with contextlib.suppress(PlaywrightError):
                quiet = float(await self.page.evaluate("window.__agent.quietMs()"))
            elapsed = loop.time() - started
            if inflight == 0 and quiet >= quiet_needed:
                return SettleResult("settled", int(elapsed * 1000))
            if elapsed >= timeout:
                outcome = f"timeout(inflight={inflight})" if inflight else "dom_never_quiet"
                return SettleResult(outcome, int(elapsed * 1000))
            await asyncio.sleep(0.05)

    async def show(self, *, box: FloatRect | None = None, caption: str | None = None) -> None:
        args: dict[str, Any] = {}
        if box is not None:
            args["x"] = box["x"] + box["width"] / 2
            args["y"] = box["y"] + box["height"] / 2
            args["rect"] = box
        if caption is not None:
            args["caption"] = caption[:MAX_CAPTION_CHARS]
        with contextlib.suppress(PlaywrightError):
            await self.page.evaluate("(a) => window.__agent.show(a)", args)

    async def take_flags(self) -> list[dict[str, Any]]:
        with contextlib.suppress(PlaywrightError):
            flags: list[dict[str, Any]] = await self.page.evaluate("window.__agent.takeFlags()")
            return flags
        return []

    async def login(self) -> None:
        await self.page.goto(self.pack.start_url, wait_until="domcontentloaded")
        label = self.pack.login_button
        if label:
            button = self.page.get_by_role("button", name=label, exact=True)
            await button.click()
            await button.wait_for(state="detached", timeout=20_000)
        await self.settle()

    async def goto_route(self, route: str, say: str | None = None) -> SettleResult:
        if not self.pack.route_allowed(route):
            raise RouteBlockedError(f"blocked route: {route}")
        if say:
            await self.show(caption=say)
            await self._lead()
        await self.page.evaluate("(h) => { location.hash = h; }", route)
        result = await self.settle()
        flags = await self.take_flags()
        if flags:
            raise RouteBlockedError(f"blocked route: {flags[0].get('hash', route)}")
        return result

    async def observe(self, scope: Scope = "main") -> Observation:
        return await observe(self.page, self.pack, scope)

    async def evidence(self) -> dict[str, Any]:
        pack = self.pack
        try:
            data: dict[str, Any] = await self.page.evaluate(
                EVIDENCE_JS,
                {
                    "fieldError": pack.field_error,
                    "popover": pack.popover,
                    "modal": pack.modal,
                    "toast": pack.toast,
                },
            )
        except PlaywrightError:
            return {
                "hash": "",
                "errors": [],
                "popovers": [],
                "toasts": [],
                "modal": None,
                "buttons": [],
            }
        return data

    async def click(self, ref: int, say: str | None = None) -> SettleResult:
        locator = await self._target(ref, say)
        await locator.click(timeout=5_000)
        return await self.settle()

    async def fill(
        self, ref: int, value: str, say: str | None = None, submit: bool = False
    ) -> SettleResult:
        locator = await self._target(ref, say)
        await locator.fill(value, timeout=5_000)
        if submit:
            await locator.press("Enter", timeout=5_000)
        else:
            with contextlib.suppress(PlaywrightError):
                await locator.blur(timeout=2_000)
        return await self.settle()

    async def select_option(self, ref: int, option: str, say: str | None = None) -> str:
        locator = await self._target(ref, say)
        control = locator.locator(
            "xpath=ancestor::*[contains(concat(' ', normalize-space(@class), ' '), "
            "' selectize-control ')][1]"
        )
        if await control.count():
            return await self._pick_dropdown(control, option)
        options = await locator.evaluate(OPTIONS_JS)
        if options is None:
            raise ActionError("that control is not a dropdown")
        label = pick_option(options, option)
        if label is None:
            listed = ", ".join(o for o in options if o.strip())
            raise ActionError(f'there is no option "{option}". The options are: {listed}')
        await locator.select_option(label=label, timeout=5_000)
        await self.settle()
        shown: str = await locator.evaluate(SELECTED_JS)
        if normalize(shown) != normalize(label):
            raise ActionError(f'the dropdown still shows "{shown}"')
        return shown

    async def _pick_dropdown(self, control: Any, option: str) -> str:
        await control.click(timeout=5_000)
        entries = self.page.locator(".selectize-dropdown:visible .option")
        await entries.first.wait_for(state="attached", timeout=3_000)
        await asyncio.sleep(0.3)
        options = [t.strip() for t in await entries.all_inner_texts()]
        label = pick_option(options, option)
        if label is None:
            await self.page.keyboard.press("Escape")
            listed = ", ".join(o for o in options if o)
            raise ActionError(f'there is no option "{option}". The options are: {listed}')
        await entries.nth(options.index(label)).click(timeout=5_000)
        await self.settle()
        shown: str = (await control.locator(".item").first.inner_text(timeout=3_000)).strip()
        if normalize(shown) != normalize(label):
            raise ActionError(f'the dropdown still shows "{shown}"')
        return shown

    async def choose(
        self, ref: int, text: str, index: int | None = None, say: str | None = None
    ) -> ChooseResult:
        locator = await self._target(ref, say)
        if await locator.input_value():
            raise ActionError("this field already holds a value: clear it with unset first")
        await locator.click(timeout=5_000)
        await locator.fill("", timeout=5_000)
        await locator.press_sequentially(text, delay=30, timeout=10_000)
        candidates = await self._suggestions()
        if not candidates:
            await self._abandon(locator)
            return ChooseResult("none")
        picked = pick_candidate(candidates, text, index)
        if picked is None:
            await self._abandon(locator)
            return ChooseResult("ambiguous", candidates=tuple(first_line(c) for c in candidates))
        await (
            self.page.locator(f"{self.pack.suggestion} >> visible=true")
            .nth(picked)
            .click(timeout=5_000)
        )
        await self.settle()
        chosen = first_line(candidates[picked])
        shown: str = await locator.evaluate(FIELD_TEXT_JS)
        status = "selected" if normalize(chosen) in normalize(shown) else "unconfirmed"
        return ChooseResult(status, chosen, shown)

    async def unset(self, ref: int, item: str | None = None, say: str | None = None) -> str:
        locator = await self._target(ref, say)
        marked = await locator.evaluate(
            MARK_CLEAR_JS, {"selector": self.pack.clear_selector, "item": item or ""}
        )
        if not marked:
            what = f'"{item}"' if item else "a value"
            raise ActionError(f"there is nothing to clear for {what} in that field")
        try:
            await self.page.locator("[data-agent-clear]").first.click(timeout=5_000)
        finally:
            with contextlib.suppress(PlaywrightError):
                await self.page.evaluate(
                    "() => document.querySelectorAll('[data-agent-clear]')"
                    ".forEach((e) => e.removeAttribute('data-agent-clear'))"
                )
        await self.settle()
        shown: str = await locator.evaluate(FIELD_TEXT_JS)
        if item and normalize(item) in normalize(shown):
            raise ActionError(f'the field still shows "{item}"')
        return shown

    async def _suggestions(self) -> list[str]:
        suggestions = self.page.locator(f"{self.pack.suggestion} >> visible=true")
        deadline = asyncio.get_running_loop().time() + 4.0
        texts: list[str] = []
        while asyncio.get_running_loop().time() < deadline:
            if await suggestions.count():
                await asyncio.sleep(0.3)
                texts = [t.strip() for t in await suggestions.all_inner_texts() if t.strip()]
                if texts:
                    return texts
            await asyncio.sleep(0.1)
        return texts

    async def _abandon(self, locator: Any) -> None:
        with contextlib.suppress(PlaywrightError):
            await locator.fill("", timeout=3_000)
            await locator.press("Escape", timeout=3_000)

    async def _lead(self) -> None:
        lead = min(max(self.settings.visual_lead_ms, 0), MAX_LEAD_MS)
        if lead:
            await asyncio.sleep(lead / 1000)

    async def _target(self, ref: int, say: str | None) -> Any:
        locator = locate_ref(self.page, ref)
        if await locator.count() == 0:
            raise RefNotFoundError
        await locator.scroll_into_view_if_needed(timeout=3_000)
        box = await locator.bounding_box()
        await self.show(box=box, caption=say)
        await self._lead()
        return locator


class BrowserHost:
    def __init__(self, pack: Pack, settings: Settings) -> None:
        self.pack = pack
        self.settings = settings
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)

    async def stop(self) -> None:
        if self._browser is not None:
            with contextlib.suppress(PlaywrightError):
                await self._browser.close()
        if self._playwright is not None:
            await self._playwright.stop()
        self._browser = self._playwright = None

    async def open_session(self) -> BrowserSession:
        if self._browser is None:
            raise RuntimeError("BrowserHost.start() has not been called")
        pack = self.pack
        width, height = pack.viewport
        context = await self._browser.new_context(
            viewport={"width": width, "height": height},
            accept_downloads=False,
            service_workers="block",
            locale="en-US",
        )

        async def guard(route: Route) -> None:
            parts = urlsplit(route.request.url)
            allowed = parts.scheme in ("http", "https") and pack.host_allowed(parts.hostname)
            with contextlib.suppress(PlaywrightError):
                if allowed:
                    await route.continue_()
                else:
                    await route.abort()

        await context.route("**/*", guard)
        routes = json.dumps({"routes": pack.routes})
        await context.add_init_script(OVERLAY_JS.replace("/*CFG*/null", routes))
        page = await context.new_page()
        page.set_default_timeout(10_000)
        session = BrowserSession(pack, self.settings, context, page)
        try:
            await session.login()
        except BaseException:
            await session.close()
            raise
        return session
