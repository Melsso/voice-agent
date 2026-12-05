import asyncio
import json
import logging
import socket
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from playwright.async_api import Browser, Playwright, async_playwright

logger = logging.getLogger(__name__)


class BrowserConnection:
    def __init__(self, cdp_host: str, cdp_port: int, timeout: float) -> None:
        self.cdp_host = cdp_host
        self.cdp_port = cdp_port
        self.timeout = timeout

        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    @property
    def connected(self) -> bool:
        return self._browser is not None and self._browser.is_connected()

    def _resolve_websocket_url(self) -> str:
        browser_ip = socket.gethostbyname(self.cdp_host)
        host = f"{browser_ip}:{self.cdp_port}"
        endpoint = f"http://{self.cdp_host}:{self.cdp_port}/json/version"
        request = Request(endpoint, headers={"Host": host})

        try:
            with urlopen(request, timeout=self.timeout) as response:
                version = json.load(response)
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ConnectionError(
                f"Could not retrieve Chromium CDP endpoint from {endpoint}"
            ) from exc

        websocket_url = version.get("webSocketDebuggerUrl")
        if not isinstance(websocket_url, str):
            raise ConnectionError("CDP response did not contain a WebSocket URL")

        parsed = urlsplit(websocket_url)
        if parsed.scheme not in {"ws", "wss"} or not parsed.path:
            raise ConnectionError(f"Invalid Chromium WebSocket URL: {websocket_url}")

        return urlunsplit(
            (parsed.scheme, host, parsed.path, parsed.query, parsed.fragment)
        )

    async def connect(self) -> Browser:
        if self._browser is not None and self.connected:
            return self._browser

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        websocket_url = await asyncio.to_thread(self._resolve_websocket_url)
        self._browser = await self._playwright.chromium.connect_over_cdp(
            websocket_url,
            timeout=self.timeout * 1000,
        )
        logger.info("Connected to Chromium over CDP")
        return self._browser

    async def disconnect(self) -> None:
        if self._playwright is not None:
            await self._playwright.stop()
        self._playwright = None
        self._browser = None