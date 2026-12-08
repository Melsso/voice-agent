import asyncio
import logging
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, Page

from browser_runtime.config import Settings
from browser_runtime.connection import BrowserConnection
from browser_runtime.control import Fingerprint

logger = logging.getLogger(__name__)


class TabError(Exception):
    """Raised for problems the model should see and can react to."""


class BrowserRuntime:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._connection = BrowserConnection(
            settings.cdp_host, settings.cdp_port, settings.cdp_timeout
        )
        self._context: BrowserContext | None = None
        self._pages: dict[int, Page] = {}
        self._ids: dict[Page, int] = {}
        self._next_id = 1
        self._active: int | None = None
        self.lock = asyncio.Lock()

    async def ensure(self) -> BrowserContext:
        if self._context is not None and self._connection.connected:
            return self._context

        browser = await self._connection.connect()
        if not browser.contexts:
            raise RuntimeError("Connected Chromium has no browser context")
        self._bind(browser.contexts[0])
        return browser.contexts[0]

    async def close(self) -> None:
        await self._connection.disconnect()
        self._context = None

    def fingerprint(self) -> Fingerprint:
        if self._active is None:
            return (None, None)
        page = self._pages.get(self._active)
        return (self._active, page.url if page is not None else None)


    def _bind(self, context: BrowserContext) -> None:
        self._context = context
        self._pages.clear()
        self._ids.clear()
        self._active = None

        context.on("page", self._register)
        for page in context.pages:
            self._register(page)

    def _register(self, page: Page) -> None:
        if page in self._ids:
            return
        tab_id = self._next_id
        self._next_id += 1
        self._pages[tab_id] = page
        self._ids[page] = tab_id
        if self._active is None:
            self._active = tab_id
        page.on("close", lambda _page: self._unregister(page))

    def _unregister(self, page: Page) -> None:
        tab_id = self._ids.pop(page, None)
        if tab_id is None:
            return
        self._pages.pop(tab_id, None)
        if self._active == tab_id:
            self._active = next(reversed(self._pages), None)

    def _page(self, tab_id: int | None) -> tuple[int, Page]:
        resolved = self._active if tab_id is None else tab_id
        if resolved is None:
            raise TabError("There are no open tabs. Use open_tab first.")
        page = self._pages.get(resolved)
        if page is None:
            open_ids = sorted(self._pages) or "none"
            raise TabError(f"Tab {resolved} does not exist. Open tab ids: {open_ids}")
        return resolved, page

    async def list_tabs(self) -> dict[str, Any]:
        await self.ensure()
        tabs = [
            {
                "id": tab_id,
                "url": page.url,
                "title": await page.title(),
                "active": tab_id == self._active,
            }
            for tab_id, page in self._pages.items()
        ]
        return {"tabs": tabs, "active_tab_id": self._active}

    async def open_tab(self, url: str | None) -> dict[str, Any]:
        context = await self.ensure()
        page = await context.new_page()
        self._register(page)
        tab_id = self._ids[page]
        self._active = tab_id
        await page.bring_to_front()
        if url:
            await self._goto(page, url)
        return {"id": tab_id, "url": page.url, "title": await page.title()}

    async def close_tab(self, tab_id: int) -> dict[str, Any]:
        await self.ensure()
        _, page = self._page(tab_id)
        await page.close()
        self._unregister(page)
        return {"closed": tab_id, "active_tab_id": self._active}

    async def switch_tab(self, tab_id: int) -> dict[str, Any]:
        await self.ensure()
        resolved, page = self._page(tab_id)
        self._active = resolved
        await page.bring_to_front()
        return {"active_tab_id": resolved, "url": page.url, "title": await page.title()}

    async def navigate(self, url: str, tab_id: int | None) -> dict[str, Any]:
        await self.ensure()
        resolved, page = self._page(tab_id)
        status = await self._goto(page, url)
        return {
            "tab_id": resolved,
            "url": page.url,
            "title": await page.title(),
            "status": status,
        }

    async def snapshot(self, tab_id: int | None) -> dict[str, Any]:
        await self.ensure()
        resolved, page = self._page(tab_id)
        text = await page.locator("body").aria_snapshot()
        limit = self._settings.snapshot_max_chars
        return {
            "tab_id": resolved,
            "url": page.url,
            "title": await page.title(),
            "snapshot": text[:limit],
            "truncated": len(text) > limit,
        }

    async def _goto(self, page: Page, url: str) -> int | None:
        target = _normalize_url(url)
        response = await page.goto(
            target,
            wait_until="domcontentloaded",
            timeout=self._settings.navigation_timeout_ms,
        )
        return response.status if response else None


def _normalize_url(url: str) -> str:
    url = url.strip()
    if url == "about:blank":
        return url
    if "://" not in url:
        url = f"https://{url}"
    if urlsplit(url).scheme not in {"http", "https"}:
        raise TabError("Only http and https URLs are allowed.")
    return url