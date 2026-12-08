import asyncio
from collections.abc import Awaitable, Callable
from json import JSONDecodeError
from typing import Any
from urllib.parse import urlsplit

from mcp.server.fastmcp import Context, FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from browser_runtime.config import Settings
from browser_runtime.control import RunControl, StoppedByUser
from browser_runtime.runtime import BrowserRuntime
from browser_runtime.steps import Steps

settings = Settings()
runtime = BrowserRuntime(settings)
control = RunControl()

mcp = FastMCP("browser-runtime", host=settings.host, port=settings.port)

STOPPED_NOTE = (
    "The user stopped this action before it finished. Do not retry it; "
    "check the current page state before doing anything else."
)

StepBody = Callable[[Steps], Awaitable[dict[str, Any]]]


async def run_steps(ctx: Context, body: StepBody) -> dict[str, Any]:
    async with runtime.lock:
        steps = Steps(control, ctx, settings.narration_ack_timeout_seconds)
        try:
            return await body(steps)
        except StoppedByUser:
            return {
                "stopped": True,
                "completed_steps": steps.completed,
                "note": STOPPED_NOTE,
            }


def _host(url: str) -> str:
    candidate = url if "://" in url else f"https://{url}"
    return urlsplit(candidate).netloc or url


@mcp.tool()
async def list_tabs() -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.list_tabs()


@mcp.tool()
async def open_tab(ctx: Context, url: str | None = None) -> dict[str, Any]:
    async def body(steps: Steps) -> dict[str, Any]:
        async with steps.step("Opening a new tab"):
            tab = await runtime.open_tab(None)
        if not url:
            return tab
        async with steps.step(f"Loading {_host(url)}"):
            loaded = await runtime.navigate(url, tab["id"])
        return {
            "id": tab["id"],
            "url": loaded["url"],
            "title": loaded["title"],
            "status": loaded["status"],
        }

    return await run_steps(ctx, body)


@mcp.tool()
async def close_tab(ctx: Context, tab_id: int) -> dict[str, Any]:
    async def body(steps: Steps) -> dict[str, Any]:
        async with steps.step(f"Closing tab {tab_id}"):
            return await runtime.close_tab(tab_id)

    return await run_steps(ctx, body)


@mcp.tool()
async def switch_tab(ctx: Context, tab_id: int) -> dict[str, Any]:
    async def body(steps: Steps) -> dict[str, Any]:
        async with steps.step(f"Switching to tab {tab_id}"):
            return await runtime.switch_tab(tab_id)

    return await run_steps(ctx, body)


@mcp.tool()
async def navigate(ctx: Context, url: str, tab_id: int | None = None) -> dict[str, Any]:
    async def body(steps: Steps) -> dict[str, Any]:
        async with steps.step(f"Going to {_host(url)}"):
            return await runtime.navigate(url, tab_id)

    return await run_steps(ctx, body)


@mcp.tool()
async def snapshot(tab_id: int | None = None) -> dict[str, Any]:
    async with runtime.lock:
        return await runtime.snapshot(tab_id)


@mcp.tool()
async def wait(ctx: Context, seconds: float = 2.0) -> dict[str, Any]:
    duration = max(0.0, min(seconds, settings.wait_max_seconds))

    async def body(steps: Steps) -> dict[str, Any]:
        async with steps.step(f"Waiting {duration:g} seconds"):
            remaining = duration
            while remaining > 0:
                slice_seconds = min(0.5, remaining)
                await asyncio.sleep(slice_seconds)
                remaining -= slice_seconds
                await steps.checkpoint()
        return {"waited_seconds": duration}

    return await run_steps(ctx, body)


async def _json(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


@mcp.custom_route("/control/pause", methods=["POST"])
async def control_pause(request: Request) -> JSONResponse:
    await control.pause(runtime.fingerprint())
    return JSONResponse({"paused": True})


@mcp.custom_route("/control/resume", methods=["POST"])
async def control_resume(request: Request) -> JSONResponse:
    fingerprint = runtime.fingerprint()
    changed = await control.resume(fingerprint)
    return JSONResponse({"changed": changed, "url": fingerprint[1]})


@mcp.custom_route("/control/stop", methods=["POST"])
async def control_stop(request: Request) -> JSONResponse:
    await control.stop()
    return JSONResponse({"stopped": True})


@mcp.custom_route("/control/reset", methods=["POST"])
async def control_reset(request: Request) -> JSONResponse:
    body = await _json(request)
    await control.reset(pacing=bool(body.get("pacing", False)))
    return JSONResponse({"reset": True})


@mcp.custom_route("/control/ack", methods=["POST"])
async def control_ack(request: Request) -> JSONResponse:
    body = await _json(request)
    seq = body.get("seq")
    if isinstance(seq, int):
        await control.ack(seq)
    return JSONResponse({"acked": isinstance(seq, int)})