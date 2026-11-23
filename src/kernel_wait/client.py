"""调用 kernel-wait 网关的客户端。每个方法对应一个 HTTP 请求，返回网关给出的 JSON。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Self

import httpx
from httpx_sse import ServerSentEvent, aconnect_sse


class Client:
    def __init__(self, base_url: str) -> None:
        # 不设超时：网关按请求里的 wait 与 silence 决定何时回答，挂起是它的本职。
        self._http = httpx.AsyncClient(base_url=base_url, timeout=None)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._http.aclose()

    async def _post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = await self._http.post(path, json=body or {})
        response.raise_for_status()
        return response.json()

    async def cell(self, source: str, *, wait: float = 10, silence: float = 10) -> dict[str, Any]:
        """提交一个格子，并在它的地址上等待。"""
        return await self._post("/cells", {"source": source, "wait": wait, "silence": silence})

    async def wait(self, *on: int | str, wait: float = 10, silence: float = 10) -> dict[str, Any]:
        """在若干地址上等待；不给地址就是"此刻还没结束的任何一个"。"""
        return await self._post("/wait", {"on": list(on), "wait": wait, "silence": silence})

    async def status(self) -> dict[str, Any]:
        response = await self._http.get("/status")
        response.raise_for_status()
        return response.json()

    async def interrupt(self) -> dict[str, Any]:
        return await self._post("/interrupt")

    async def restart(self) -> dict[str, Any]:
        return await self._post("/restart")

    @asynccontextmanager
    async def stream(self, after: int | None = None) -> AsyncIterator[AsyncIterator[ServerSentEvent]]:
        """旁观流水。``after`` 是上次读到的最后一条的编号，作为 ``Last-Event-ID`` 发出。"""
        headers = {} if after is None else {"Last-Event-ID": str(after)}
        async with aconnect_sse(self._http, "GET", "/stream", headers=headers) as source:
            yield source.aiter_sse()
