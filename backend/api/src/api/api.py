from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import httpx
from contracts import is_valid_session_id
from fastapi import FastAPI, HTTPException, Request, WebSocket
from redis.asyncio import Redis
from starlette.responses import StreamingResponse

from api.config import settings
from api.sessions import SessionDirectory
from api.vnc_gateway import proxy_vnc_websocket
from api.ws_gateway import ClientSession


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    redis = Redis.from_url(
        settings.redis_url,
        socket_timeout=settings.redis_socket_timeout,
        decode_responses=True,
    )
    app.state.redis = redis
    app.state.directory = SessionDirectory(redis)
    try:
        yield
    finally:
        await redis.aclose()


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


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws")
async def client_websocket(websocket: WebSocket, session: str = "") -> None:
    if not is_valid_session_id(session):
        await websocket.close(code=1008)
        return
    state = websocket.app.state
    await ClientSession(websocket, state.redis, state.directory, session).run()


def get_connection_tokens(headers: Mapping[str, str]) -> set[str]:
    return {
        token.strip().lower()
        for token in headers.get("connection", "").split(",")
        if token.strip()
    }


def get_browser_url(base_url: str, path: str, query: str = "") -> str:
    url = f"{base_url.rstrip('/')}/{path}"
    return f"{url}?{query}" if query else url


@app.api_route(
    "/browser/{session_id}/{path:path}",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def browser_http_proxy(
    request: Request, session_id: str, path: str
) -> StreamingResponse:
    if not is_valid_session_id(session_id):
        raise HTTPException(status_code=404, detail="Unknown session")
    info = await request.app.state.directory.get_ready(session_id)
    if info is None:
        raise HTTPException(status_code=404, detail="Session is not running")

    upstream_url = get_browser_url(info.browser_url, path, request.url.query)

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


@app.websocket("/browser/{session_id}/{path:path}")
async def browser_websocket_proxy(
    websocket: WebSocket, session_id: str, path: str
) -> None:
    if path != "websockify" or not is_valid_session_id(session_id):
        await websocket.close(code=1008)
        return
    info = await websocket.app.state.directory.get_ready(session_id)
    if info is None:
        await websocket.close(code=1008)
        return
    await proxy_vnc_websocket(websocket, info)