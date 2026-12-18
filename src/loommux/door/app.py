"""门：一个地址上的对象协议、检查器、loommux 的页面，三条交回醒来那一页的路由，一条交回历史里那一页的，与一条按住的路由。

醒来那一页只在观察者那一侧出生（``Wakeup`` 显示的那一刻）；守护者、对象协议与检查器交出的都是状态，状态里是原文。
手里没有这个 Python 包的读者（curl、浏览器、命令行）要那一页，就由住在门里的观察者替它等：路由在服务端
调 :func:`loommux.cell`、:func:`loommux.look`、:func:`loommux.wait`，把那一页原样交回（:ref:`Agent 那扇门与自己的页面`）。
MCP 门（:mod:`loommux.door.mcp`）调的也是这三个函数。进程入口与 IPython 里的 ``Workbench.serve(app=…)``
都用 :func:`create_app`。

按住（``POST /kernels/{kernel}/attend``）是在场的另一种踩法：连接开着就算一处在场。门与守护者同一个进程，连接的开始与断开
它当场知道，就向在场簿投“来了一位”“走了一位”（:ref:`在场：有人一直踩，就别收`的“按住由门来翻译”）；成对投递的那一段
在 :mod:`loommux.door.attendance`，与 MCP 门共用。
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime
from hypermorph.http.application import create_app as create_runtime_app
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.types import ASGIApp, Receive, Scope, Send

from loommux.contract import logs
from loommux.contract.estimates import RENAMED
from loommux.door.attendance import attending, until_gone
from loommux.door.lookup import NoKernelError, find_kernel
from loommux.observer import waiting
from loommux.observer.page import Wakeup

if TYPE_CHECKING:
    from loommux.door.mcp.door import McpDoor

BROWSER = Path(__file__).parents[1] / "browser"
"""页面工程的构建产物（``just web``）；不进 Git，构建以前不存在。"""

type Seconds = Annotated[float | None, Field(gt=0)]

# 交回那一页的几条路由与按住；其余的路径（对象协议、检查器、页面）都是对象协议那扇门。
_ROUTE = re.compile(r"/kernels/.+/(cell|look|wait|attend|page)")


class _Door:
    """按路径把这次请求走的是哪扇门放进上下文：命令里、观察者里写的日志都带上它（:doc:`/explanation/logs`）。

    纯 ASGI，不经 Starlette 的 BaseHTTPMiddleware：那会把路由放进另一个任务，上下文传不过去。MCP 的工具在会话自己的任务里
    执行，不从这里继承，它在工具里自己设。
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            logs.DOOR.set("route" if _ROUTE.fullmatch(scope["path"]) else "protocol")
        await self._app(scope, receive, send)


class _Body(BaseModel):
    """三条路由的请求体：不认的字段拒收，不静默丢掉。

    pydantic 默认丢掉不认的字段：旧名字 ``{"timeout": 30}`` 会被收下，照默认的 10 秒等，写的人以为说过了
    （:ref:`预估写成对工作的断言`）。旧的两个名字拒收时说出新的写法，同 Python 入口。"""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _renamed(cls, data: object) -> object:
        if isinstance(data, dict) and (old := [name for name in ("timeout", "silence") if name in data]):
            raise ValueError("；".join(RENAMED[name] for name in old))
        return data


class CellRequest(_Body):
    """``POST /kernels/{kernel}/cell`` 的请求体：字段与 :func:`loommux.cell` 的参数同名。"""

    source: Annotated[str, Field(min_length=1)]
    full_output: bool = False
    watches: list[str] = []
    done_within: Seconds = None
    longest_quiet: Seconds = None


class LookRequest(_Body):
    """``POST /kernels/{kernel}/look`` 的请求体：字段与 :func:`loommux.look` 的参数同名。"""

    source: Annotated[str, Field(min_length=1)]
    full_output: bool = False
    done_within: Seconds = None
    longest_quiet: Seconds = None


class WaitRequest(_Body):
    """``POST /kernels/{kernel}/wait`` 的请求体：字段与 :func:`loommux.wait` 不给唤醒条件时的参数同名。"""

    watches: list[str] = []
    done_within: Seconds = None
    longest_quiet: Seconds = None


def create_app(runtime: Runtime, *, browser: Path = BROWSER, mcp: McpDoor | None = None) -> FastAPI:
    """为宿主的 Runtime 装配一个地址：对象协议、挂在 ``/inspector`` 的检查器、页面，交回那一页的几条路由，与按住的路由；给了 MCP 门时它挂在 ``/mcp``。

    页面还没构建（``browser`` 不存在）时只是不挂 ``/`` 与 ``/assets``：协议、检查器与这几条路由不必等页面。

    :param runtime: 守护者托在其中的 Runtime。
    :param browser: 页面构建产物的目录。
    :param mcp: MCP 门（:class:`loommux.door.mcp.door.McpDoor`）。同一个对象也交给 ``daemon(…, mcp=…)``：会话管理由守护者进入，
        这里只挂它。
    """

    app = create_runtime_app(runtime)
    app.add_middleware(_Door)
    app.mount("/inspector", create_runtime_app(runtime, inspector=True), name="inspector")
    if mcp is not None:
        app.mount("/mcp", mcp.app, name="mcp")

    async def cell(kernel: str, body: CellRequest, request: Request) -> Response:
        """交一格并等，交回醒来那一页。"""

        def wait(handle: ObjectHandle[Any]) -> Awaitable[Wakeup]:
            return waiting.cell(
                handle,
                body.source,
                full_output=body.full_output,
                watches=body.watches,
                done_within=body.done_within,
                longest_quiet=body.longest_quiet,
            )

        return await _page(runtime, request, kernel, "cell", wait)

    async def look(kernel: str, body: LookRequest, request: Request) -> Response:
        """看一眼并等，交回醒来那一页。"""

        def wait(handle: ObjectHandle[Any]) -> Awaitable[Wakeup]:
            return waiting.look(
                handle, body.source, full_output=body.full_output, done_within=body.done_within, longest_quiet=body.longest_quiet
            )

        return await _page(runtime, request, kernel, "look", wait)

    async def keep_waiting(kernel: str, body: WaitRequest, request: Request) -> Response:
        """接着等主壳此刻的这一格、上一页上没着落的或点名的监视，交回醒来那一页。"""

        def wait(handle: ObjectHandle[Any]) -> Awaitable[Wakeup]:
            return waiting.wait(handle, watches=body.watches, done_within=body.done_within, longest_quiet=body.longest_quiet)

        return await _page(runtime, request, kernel, "wait", wait)

    async def attend(kernel: str) -> Response:
        """按住：连接开着，这个 kernel 所在的一家就算有人在；断开就算走了。kernel 被回收时以 ended 结束。"""

        return await _attendance(runtime, kernel)

    # 组里的号带 /（7/2）：路径参数照对象协议的 {object_id:path} 收下整段。
    app.add_api_route("/kernels/{kernel:path}/cell", cell, methods=["POST"], response_class=PlainTextResponse)
    app.add_api_route("/kernels/{kernel:path}/look", look, methods=["POST"], response_class=PlainTextResponse)
    app.add_api_route("/kernels/{kernel:path}/wait", keep_waiting, methods=["POST"], response_class=PlainTextResponse)
    app.add_api_route("/kernels/{kernel:path}/cells/{number:int}/page", partial(_history_page, runtime), methods=["GET"])
    app.add_api_route("/kernels/{kernel:path}/attend", attend, methods=["POST"], response_class=PlainTextResponse)
    if browser.is_dir():
        _mount_page(app, browser)
    return app


def _mount_page(app: FastAPI, browser: Path) -> None:
    # 构建以 /assets/ 为基础路径，入口页里的脚本与样式都从这里取。
    app.mount("/assets", StaticFiles(directory=browser), name="loommux-assets")

    async def page() -> FileResponse:
        return FileResponse(browser / "index.html")

    app.add_api_route("/", page, methods=["GET"], include_in_schema=False)


async def _page(
    runtime: Runtime,
    request: Request,
    kernel: str,
    kind: Literal["cell", "look", "wait"],
    wait: Callable[[ObjectHandle[Any]], Awaitable[Wakeup]],
) -> Response:
    """在门里替读的人等：取这个号的 kernel，等它醒来，交回那一页；读的人走开，这次等待随之取消。

    交回的正文是那一页，响应头写着这一页是哪一格的、为什么醒（:func:`_page_headers`）：正文由 Python 画，读的人要
    对这页做对账的那几样（票号、槽、醒来的原因）只有画它的人知道，不该由读的人从正文里猜。
    """

    async with PythonClient.local(runtime) as client:
        try:
            handle = await find_kernel(client, kernel)
        except NoKernelError as missing:
            waiting.refused_at_door(kind, kernel, "missing", "route")
            return PlainTextResponse(str(missing), status_code=404)
        try:
            woke = await _unless_gone(request, lambda: wait(handle))
        except CommandUnavailableError as refused:
            return PlainTextResponse(str(refused), status_code=409)
        except ValueError as wrong:
            return PlainTextResponse(str(wrong), status_code=422)
    if woke is None:
        # 读的人已经走了，这份回答没人收。
        return Response(status_code=499)
    return PlainTextResponse(repr(woke), headers=_page_headers(woke))


async def _history_page(runtime: Runtime, kernel: str, number: int) -> Response:
    """历史里一格的那一页：人翻历史时看 Agent 读到了什么，不交格子，不等。

    按块写成 JSON：读它的是页面，图要画出来（:ref:`取：各扇门各取所需`）。
    """

    async with PythonClient.local(runtime) as client:
        try:
            page = await waiting.page_of(await find_kernel(client, kernel), number)
        except NoKernelError as missing:
            return PlainTextResponse(str(missing), status_code=404)
        except CommandUnavailableError as refused:
            return PlainTextResponse(str(refused), status_code=409)
    if page is None:
        return PlainTextResponse(f"kernel {kernel} 的这一生没有 In [{number}]", status_code=404)
    blocks, omitted = page
    return JSONResponse({"blocks": [{"text": block} if isinstance(block, str) else asdict(block) for block in blocks], "omitted": omitted})


def _page_headers(woke: Wakeup) -> dict[str, str]:
    """这一页是什么：哪个槽、哪张票、为什么醒（:ref:`门`）。

    只在真的交回一页时带：404、409、422 交回的是一句原因，没有页。槽只有两种；一眼在 ``Wakeup`` 里叫 ``glance``，
    门这一侧的名字与三条路由一样（``cell``、``look``）。票号可以没有：接着等主壳的那一页没有票，一眼的那一页也没有
    （一眼不进历史，``keeper/kernel.py`` 的 ``look``；``Wakeup`` 认得一眼的票，只为一眼被重启清掉时那一页说得出是哪一眼）。
    """

    headers = {"Loommux-Slot": "look" if woke.slot == "glance" else "cell", "Loommux-Reason": woke.reason}
    if woke.slot == "cell" and woke.ticket is not None:
        headers["Loommux-Ticket"] = woke.ticket
    return headers


async def _unless_gone(request: Request, wait: Callable[[], Awaitable[Wakeup]]) -> Wakeup | None:
    """运行 ``wait``；读的人先断开时取消它，交回 None。

    请求体已经读完，此后 ASGI 的 receive 只在连接断开时交回 ``http.disconnect``：服务器不会因为断开就取消普通路由，
    所以让等待与它赛跑。格子已经交出去，取消的只是这次等待。
    """

    woke: Wakeup | None = None
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:

        async def leave() -> None:
            while (await request.receive())["type"] != "http.disconnect":
                pass
            tasks.cancel_scope.cancel()

        tasks.start_soon(leave)
        try:
            woke = await wait()
        except Exception as error:  # noqa: BLE001 - 交回任务组外面再抛：任务组会把它包进 ExceptionGroup
            failure = error
        finally:
            tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure
    return woke


async def _attendance(runtime: Runtime, kernel: str) -> Response:
    """按住的入口：不是 kernel 回 404，正在回收回 409，其余交给 :class:`_Attending` 开着。"""

    async with PythonClient.local(runtime) as client:
        try:
            handle = await find_kernel(client, kernel)
        except NoKernelError as missing:
            return PlainTextResponse(str(missing), status_code=404)
        if (await handle.snapshot()).to_dict()["status"] == "stopping":
            return PlainTextResponse(f"kernel {kernel} 正在回收，按不住", status_code=409)
    return _Attending(runtime, kernel)


class _Attending(Response):
    """按住的回应：``text/event-stream``，开头一条 ``attending``；kernel 被回收或不在了时一条 ``ended`` 写明原因，然后结束。

    来了一位与走了一位成对，所以按住的整段都在这一个任务里、在 :func:`attending` 之内：断开、ended 或出错都投“走了”。
    不交给 ``StreamingResponse``：它不关闭正文的迭代器，ASGI 2.4 以上也不听断开，迭代器停在等待里时“走了”要等到它被回收。
    中间不写心跳：本机上按住的一方退出，连接随之关闭（:ref:`在场：有人一直踩，就别收`的实测）。
    """

    def __init__(self, runtime: Runtime, kernel: str) -> None:
        super().__init__(status_code=200)
        # 回应开着就是按住，没有长度：Response 按空正文写下的 Content-Length 在这里不成立。
        self.raw_headers = [(b"content-type", b"text/event-stream; charset=utf-8"), (b"cache-control", b"no-cache")]
        self._runtime = runtime
        self._kernel = kernel

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        del scope
        await send({"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers})
        async with attending(self._runtime, self._kernel), anyio.create_task_group() as tasks:

            async def leave() -> None:
                while (await receive())["type"] != "http.disconnect":
                    pass
                tasks.cancel_scope.cancel()

            tasks.start_soon(leave)
            await send(_event("attending", f"按住 {self._kernel}：连接开着就算有人在，断开就算走了"))
            await send(_event("ended", await until_gone(self._runtime, self._kernel)))
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            tasks.cancel_scope.cancel()


def _event(kind: str, data: str) -> dict[str, object]:
    return {"type": "http.response.body", "body": f"event: {kind}\ndata: {data}\n\n".encode(), "more_body": True}
