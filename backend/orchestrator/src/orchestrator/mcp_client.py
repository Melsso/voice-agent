import asyncio
import logging

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client as _connect_http
from mcp.shared.session import ProgressFnT
from mcp.types import CallToolResult, TextContent

from orchestrator.llm.base import ToolSpec

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 15.0


class ToolClient:
    def __init__(self, url: str) -> None:
        self._url = url
        self._session: ClientSession | None = None
        self._owner: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()

    @property
    def _connected(self) -> bool:
        return (
            self._session is not None
            and self._owner is not None
            and not self._owner.done()
        )

    async def _own(self, ready: asyncio.Event) -> None:
        try:
            async with (
                _connect_http(self._url) as streams,
                ClientSession(streams[0], streams[1]) as session
            ):
                await session.initialize()
                self._session = session
                ready.set()
                await self._stop.wait()
        finally:
            self._session = None

    async def _start(self) -> None:
        self._stop = asyncio.Event()
        ready = asyncio.Event()
        owner = asyncio.create_task(self._own(ready))
        waiter = asyncio.create_task(ready.wait())
        try:
            await asyncio.wait(
                {owner, waiter},
                return_when=asyncio.FIRST_COMPLETED,
                timeout=CONNECT_TIMEOUT_SECONDS,
            )
        finally:
            waiter.cancel()

        if not ready.is_set():
            error = owner.exception() if owner.done() and not owner.cancelled() else None
            owner.cancel()
            raise ConnectionError(f"Could not connect to MCP server at {self._url}") from error

        self._owner = owner
        logger.info("Connected to MCP server at %s", self._url)

    async def _reset(self) -> None:
        owner, self._owner = self._owner, None
        if owner is None:
            return
        if owner.done():
            if not owner.cancelled():
                owner.exception()
            return
        self._stop.set()
        try:
            await asyncio.wait_for(owner, timeout=5)
        except TimeoutError:
            logger.warning("Timed out waiting for MCP connection to close")

    async def _ensure(self) -> ClientSession:
        async with self._lock:
            if not self._connected:
                await self._reset()
                await self._start()
        assert self._session is not None
        return self._session

    async def _drop(self) -> None:
        async with self._lock:
            await self._reset()

    async def start(self) -> None:
        await self._ensure()

    async def close(self) -> None:
        await self._drop()

    async def list_tools(self) -> list[ToolSpec]:
        session = await self._ensure()
        try:
            result = await session.list_tools()
        except Exception:
            await self._drop()
            raise
        return [
            ToolSpec(name=t.name, description=t.description or "", input_schema=t.inputSchema)
            for t in result.tools
        ]

    async def call(
        self,
        name: str,
        arguments: dict,
        on_progress: ProgressFnT | None = None,
    ) -> tuple[str, bool]:
        session = await self._ensure()
        try:
            result = await session.call_tool(
                name, arguments, progress_callback=on_progress
            )
        except Exception:
            await self._drop()
            raise
        return _render(result), bool(result.isError)


def _render(result: CallToolResult) -> str:
    parts: list[str] = []
    for block in result.content:
        if isinstance(block, TextContent):
            parts.append(block.text)
        else:
            parts.append(f"[{block.type} content omitted]")
    return "\n".join(parts) or "(no output)"