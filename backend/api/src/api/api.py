import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from starlette.responses import StreamingResponse
from starlette.websockets import WebSocketState
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from api.config import settings
from api.vnc_gateway import proxy_vnc_websocket
from api.ws_gateway import ClientSession


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        yield
    finally:
        await app.state.redis.aclose()


app = FastAPI(title="Browser Agent API", lifespan=lifespan)

HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}

WEBSOCKET_MAX_SIZE = 32 * 1024 * 1024
WEBSOCKET_MAX_QUEUE = 4


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws")
async def client_websocket(websocket: WebSocket) -> None:
    await ClientSession(websocket, websocket.app.state.redis).run()


def get_connection_tokens(headers: Mapping[str, str]) -> set[str]:
    return {
        token.strip().lower()
        for token in headers.get("connection", "").split(",")
        if token.strip()
    }


def get_browser_url(path: str, query: str = "") -> str:
    url = f"{settings.browser_http_url.rstrip('/')}/{path}"
    return f"{url}?{query}" if query else url


def get_browser_websocket_url(path: str, query: str = "") -> str:
    parsed = urlsplit(settings.browser_http_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"

    return urlunsplit(
        (
            scheme,
            parsed.netloc,
            f"/{path}",
            query,
            "",
        )
    )


async def close_websocket(websocket: WebSocket, code: int) -> None:
    if (
        websocket.client_state == WebSocketState.CONNECTED
        and websocket.application_state == WebSocketState.CONNECTED
    ):
        await websocket.close(code=code)


@app.api_route(
    "/browser/{path:path}",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def browser_http_proxy(request: Request, path: str) -> StreamingResponse:
    upstream_url = get_browser_url(path, request.url.query)

    excluded_request_headers = (
        HOP_BY_HOP_HEADERS | get_connection_tokens(request.headers) | {"host"}
    )

    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in excluded_request_headers
    }

    client = httpx.AsyncClient(timeout=settings.proxy_timeout)

    try:
        upstream_request = client.build_request(
            method=request.method,
            url=upstream_url,
            headers=headers,
            content=request.stream(),
        )
        upstream_response = await client.send(upstream_request, stream=True)
    except httpx.TimeoutException as exc:
        await client.aclose()
        raise HTTPException(
            status_code=504,
            detail="Browser service timed out",
        ) from exc
    except httpx.RequestError as exc:
        await client.aclose()
        raise HTTPException(
            status_code=502,
            detail="Could not connect to browser service",
        ) from exc
    except Exception:
        await client.aclose()
        raise

    excluded_response_headers = (
        HOP_BY_HOP_HEADERS | get_connection_tokens(upstream_response.headers)
    )

    response_headers = {
        key: value
        for key, value in upstream_response.headers.items()
        if key.lower() not in excluded_response_headers
    }

    async def stream_response() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream_response.aiter_raw():
                yield chunk
        finally:
            await upstream_response.aclose()
            await client.aclose()

    return StreamingResponse(
        stream_response(),
        status_code=upstream_response.status_code,
        headers=response_headers,
    )


@app.websocket("/browser/{path:path}")
async def browser_websocket_proxy(websocket: WebSocket, path: str) -> None:
    if path == "websockify":
        await proxy_vnc_websocket(websocket)
        return

    upstream_url = get_browser_websocket_url(path, websocket.url.query)
    await websocket.accept()

    try:
        async with connect(
            upstream_url,
            max_size=WEBSOCKET_MAX_SIZE,
            max_queue=WEBSOCKET_MAX_QUEUE,
        ) as upstream:

            async def client_to_browser() -> None:
                while True:
                    try:
                        message = await websocket.receive()
                    except WebSocketDisconnect:
                        return

                    if message["type"] == "websocket.disconnect":
                        return

                    if message.get("text") is not None:
                        await upstream.send(message["text"])
                    elif message.get("bytes") is not None:
                        await upstream.send(message["bytes"])

            async def browser_to_client() -> None:
                async for message in upstream:
                    if isinstance(message, str):
                        await websocket.send_text(message)
                    else:
                        await websocket.send_bytes(message)

            tasks = {
                asyncio.create_task(client_to_browser()),
                asyncio.create_task(browser_to_client()),
            }

            try:
                await asyncio.wait(
                    tasks,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()

                results = await asyncio.gather(
                    *tasks,
                    return_exceptions=True,
                )

            for result in results:
                if isinstance(result, BaseException) and not isinstance(
                    result, asyncio.CancelledError
                ):
                    raise result

        await close_websocket(websocket, 1000)

    except WebSocketDisconnect:
        pass
    except (OSError, TimeoutError, WebSocketException):
        await close_websocket(websocket, 1011)