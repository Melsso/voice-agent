
import json
import socket
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from playwright.async_api import Browser, Playwright, async_playwright


class BrowserConnection:
    def __init__(
        self,
        cdp_host: str = "browser-desktop",
        cdp_port: int = 9223,
        timeout: float = 10.0,
    ) -> None:
        self.cdp_host = cdp_host
        self.cdp_port = cdp_port
        self.timeout = timeout

        self.playwright: Playwright | None = None
        self.browser: Browser | None = None

    def _get_websocket_url(self) -> str:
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
            raise ConnectionError(
                "Chromium CDP response did not contain a valid WebSocket URL"
            )

        parsed = urlsplit(websocket_url)

        if parsed.scheme not in {"ws", "wss"} or not parsed.path:
            raise ConnectionError(
                f"Invalid Chromium WebSocket URL: {websocket_url}"
            )

        return urlunsplit(
            (
                parsed.scheme,
                host,
                parsed.path,
                parsed.query,
                parsed.fragment,
            )
        )

    async def connect(self) -> Browser:
        if self.browser is not None:
            return self.browser

        self.playwright = await async_playwright().start()

        try:
            websocket_url = self._get_websocket_url()
            self.browser = await self.playwright.chromium.connect_over_cdp(
                websocket_url,
                timeout=self.timeout * 1000,
            )
            return self.browser

        except Exception:
            await self.playwright.stop()
            self.playwright = None
            self.browser = None
            raise

    async def disconnect(self) -> None:
        if self.playwright is not None:
            await self.playwright.stop()

        self.playwright = None
        self.browser = None
