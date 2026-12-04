
import asyncio

from Crypto.Cipher import DES
from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from api.config import settings

RFB_VERSION = b"RFB 003.008\n"
WEBSOCKET_MAX_SIZE = 32 * 1024 * 1024
WEBSOCKET_MAX_QUEUE = 4


def reverse_bits(value: int) -> int:
    result = 0
    for _ in range(8):
        result = (result << 1) | (value & 1)
        value >>= 1
    return result


def vnc_response(password: str, challenge: bytes) -> bytes:
    key = password.encode("utf-8")[:8].ljust(8, b"\0")
    key = bytes(reverse_bits(byte) for byte in key)
    return DES.new(key, DES.MODE_ECB).encrypt(challenge)


class WSByteStream:
    def __init__(self, websocket) -> None:
        self.websocket = websocket
        self.buffer = bytearray()

    async def readexactly(self, count: int) -> bytes:
        while len(self.buffer) < count:
            message = await self.websocket.recv()
            if not isinstance(message, bytes):
                raise ConnectionError("Expected binary RFB data")
            self.buffer.extend(message)

        result = bytes(self.buffer[:count])
        del self.buffer[:count]
        return result

    async def send(self, data: bytes) -> None:
        await self.websocket.send(data)


async def authenticate_upstream(stream: WSByteStream, password: str) -> bytes:
    version = await stream.readexactly(12)
    if not version.startswith(b"RFB 003."):
        raise ConnectionError("Unsupported upstream RFB version")

    await stream.send(version)

    count = (await stream.readexactly(1))[0]
    if count == 0:
        length = int.from_bytes(await stream.readexactly(4), "big")
        reason = await stream.readexactly(length)
        raise ConnectionError(
            "VNC server rejected connection: " + reason.decode(errors="replace")
        )

    security_types = await stream.readexactly(count)
    if 2 not in security_types:
        raise ConnectionError(
            "VNC server does not offer VNC password authentication: "
            f"{list(security_types)}"
        )

    await stream.send(b"\x02")
    challenge = await stream.readexactly(16)
    await stream.send(vnc_response(password, challenge))

    result = await stream.readexactly(4)
    if int.from_bytes(result, "big") != 0:
        length = int.from_bytes(await stream.readexactly(4), "big")
        reason = await stream.readexactly(length)
        raise ConnectionError(
            "VNC authentication failed: " + reason.decode(errors="replace")
        )

    await stream.send(b"\x01")

    header = await stream.readexactly(24)
    name_length = int.from_bytes(header[20:24], "big")
    name = await stream.readexactly(name_length)
    return header + name


async def authenticate_frontend(websocket: WebSocket) -> None:
    await websocket.send_bytes(RFB_VERSION)
    client_version = await websocket.receive_bytes()
    if not client_version.startswith(b"RFB 003."):
        raise ConnectionError("Unsupported frontend RFB version")

    await websocket.send_bytes(b"\x01\x01")
    choice = await websocket.receive_bytes()
    if choice != b"\x01":
        raise ConnectionError("Frontend selected an unsupported security type")

    await websocket.send_bytes(b"\x00\x00\x00\x00")
    client_init = await websocket.receive_bytes()
    if len(client_init) != 1:
        raise ConnectionError("Invalid frontend ClientInit")


async def close_frontend(websocket: WebSocket, code: int, reason: str = "") -> None:
    if (
        websocket.client_state == WebSocketState.CONNECTED
        and websocket.application_state == WebSocketState.CONNECTED
    ):
        await websocket.close(code=code, reason=reason)


async def proxy_vnc_websocket(websocket: WebSocket) -> None:
    await websocket.accept()

    upstream_url = settings.browser_http_url.rstrip("/")
    upstream_url = upstream_url.replace("https://", "wss://", 1)
    upstream_url = upstream_url.replace("http://", "ws://", 1)
    upstream_url += "/websockify"

    try:
        async with connect(
            upstream_url,
            max_size=WEBSOCKET_MAX_SIZE,
            max_queue=WEBSOCKET_MAX_QUEUE,
        ) as upstream_ws:
            upstream = WSByteStream(upstream_ws)

            server_init = await authenticate_upstream(
                upstream,
                settings.vnc_password.get_secret_value(),
            )

            await authenticate_frontend(websocket)
            await websocket.send_bytes(server_init)

            async def frontend_to_browser() -> None:
                while True:
                    data = await websocket.receive_bytes()
                    await upstream.send(data)

            async def browser_to_frontend() -> None:
                while True:
                    data = await upstream_ws.recv()
                    if not isinstance(data, bytes):
                        raise ConnectionError("Unexpected text frame from VNC server")
                    await websocket.send_bytes(data)

            tasks = {
                asyncio.create_task(frontend_to_browser()),
                asyncio.create_task(browser_to_frontend()),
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

                results = await asyncio.gather(*tasks, return_exceptions=True)

            for result in results:
                if isinstance(result, BaseException) and not isinstance(
                    result, (asyncio.CancelledError, WebSocketDisconnect)
                ):
                    raise result

        await close_frontend(websocket, 1000)

    except WebSocketDisconnect:
        pass
    except (ConnectionError, OSError, TimeoutError, WebSocketException):
        await close_frontend(
            websocket,
            1011,
            "VNC gateway connection failed",
        )
