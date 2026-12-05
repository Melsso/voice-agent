from typing import Any

from mcp.server.fastmcp import FastMCP

from browser_runtime.config import Settings
from browser_runtime.runtime import BrowserRuntime

settings = Settings()
runtime = BrowserRuntime(settings)
mcp = FastMCP("browser-runtime", host=settings.host, port=settings.port)


@mcp.tool()
async def list_tabs() -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.list_tabs()


@mcp.tool()
async def open_tab(url: str | None = None) -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.open_tab(url)


@mcp.tool()
async def close_tab(tab_id: int) -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.close_tab(tab_id)


@mcp.tool()
async def switch_tab(tab_id: int) -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.switch_tab(tab_id)


@mcp.tool()
async def navigate(url: str, tab_id: int | None = None) -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.navigate(url, tab_id)


@mcp.tool()
async def snapshot(tab_id: int | None = None) -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.snapshot(tab_id)