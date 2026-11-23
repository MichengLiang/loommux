"""kernel-wait 的 HTTP 面。

- ``POST /cells``：提交一个格子，并在它的地址上等待。
- ``POST /wait``：在若干地址上等待；请求被有意挂起，这就是"把我卡住"。
- ``GET /stream``：以 SSE 旁观流水，凭 ``Last-Event-ID`` 或 ``after`` 续读。
- ``GET /status``、``POST /interrupt``、``POST /restart``。

挂起的请求同时监听连接：客户端一断开，等待就被取消。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel
from sse_starlette import EventSourceResponse, JSONServerSentEvent

from kernel_wait.gateway import Address, Kernel, unless_gone


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with Kernel.running() as kernel:
        app.state.kernel = kernel
        yield


app = FastAPI(title="kernel-wait", lifespan=_lifespan)


def _kernel(request: Request) -> Kernel:
    return request.app.state.kernel


KernelOf = Annotated[Kernel, Depends(_kernel)]


class CellRequest(BaseModel):
    source: str
    wait: float = 10
    silence: float = 10


class WaitRequest(BaseModel):
    on: list[Address] = []
    wait: float = 10
    silence: float = 10


async def _held(request: Request, kernel: Kernel, on: list[Address], total: float, silence: float) -> dict[str, Any]:
    # 地址在挂起之前校验：等待在任务组里运行，从那里抛出的 KeyError 会被包进异常组。
    for address in on:
        if address not in kernel:
            raise HTTPException(404, f"没有这个地址：{address!r}")

    async def gone() -> None:
        # 请求体已经读完，此后 receive() 只会在连接断开时返回。
        while (await request.receive())["type"] != "http.disconnect":
            pass

    return await unless_gone(lambda: kernel.wait(on, total, silence), gone) or {}


@app.post("/cells")
async def run_cell(body: CellRequest, request: Request, kernel: KernelOf) -> dict[str, Any]:
    record = kernel.submit(body.source)
    return {"cell": record.address} | await _held(request, kernel, [record.address], body.wait, body.silence)


@app.post("/wait")
async def wait(body: WaitRequest, request: Request, kernel: KernelOf) -> dict[str, Any]:
    return await _held(request, kernel, body.on, body.wait, body.silence)


# SSE 用 sse-starlette，不用 fastapi.sse：FastAPI 的原生实现在客户端带着积压断开时，保活任务会抛
# BrokenResourceError 并越过应用冒出去（https://github.com/fastapi/fastapi/discussions/15725，
# 0.162.5 仍未修；tmp/sse_disconnect_repro.py 可复现）。上游修好以后可以换回 fastapi.sse。
@app.get("/stream")
async def stream(
    kernel: KernelOf,
    after: int = 0,
    last_event_id: Annotated[int | None, Header()] = None,
) -> EventSourceResponse:
    async def events() -> AsyncIterator[JSONServerSentEvent]:
        async for entry in kernel.follow(after if last_event_id is None else last_event_id):
            yield JSONServerSentEvent({"address": entry.address, "text": entry.text}, event=entry.kind, id=str(entry.seq))

    return EventSourceResponse(events())


@app.get("/status")
async def status(kernel: KernelOf) -> dict[str, Any]:
    return kernel.status()


@app.post("/interrupt")
async def interrupt(kernel: KernelOf) -> dict[str, Any]:
    await kernel.interrupt()
    return kernel.status()


@app.post("/restart")
async def restart(kernel: KernelOf) -> dict[str, Any]:
    await kernel.restart()
    return kernel.status()


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=8811)
