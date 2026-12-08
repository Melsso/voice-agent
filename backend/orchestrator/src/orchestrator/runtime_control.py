import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResumeInfo:
    changed: bool = False
    url: str | None = None


class RuntimeControl:
    def __init__(self, mcp_url: str) -> None:
        parts = urlsplit(mcp_url)
        self._client = httpx.AsyncClient(
            base_url=f"{parts.scheme}://{parts.netloc}", timeout=5.0
        )

    async def _post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = await self._client.post(path, json=body or {})
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError):
            logger.warning("Runtime control call %s failed", path, exc_info=True)
            return {}
        return data if isinstance(data, dict) else {}

    async def pause(self) -> None:
        await self._post("/control/pause")

    async def resume(self) -> ResumeInfo:
        data = await self._post("/control/resume")
        return ResumeInfo(changed=bool(data.get("changed")), url=data.get("url"))

    async def stop(self) -> None:
        await self._post("/control/stop")

    async def reset(self, *, pacing: bool) -> None:
        await self._post("/control/reset", {"pacing": pacing})

    async def ack(self, seq: int) -> None:
        await self._post("/control/ack", {"seq": seq})

    async def close(self) -> None:
        await self._client.aclose()