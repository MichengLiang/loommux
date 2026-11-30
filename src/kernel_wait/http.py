"""门：一个地址上的对象协议、检查器、kernel-wait 的页面，三条交回醒来那一页的路由，与一条按住的路由。

醒来那一页只在观察者那一侧出生（``Wakeup`` 显示的那一刻）；守护者、对象协议与检查器交出的都是状态，状态里是原文。
手里没有这个 Python 包的读者（curl、浏览器、将来经 MCP 干活的 Agent）要那一页，就由住在门里的观察者替它等：路由在服务端
调 :func:`kernel_wait.cell`、:func:`kernel_wait.look`、:func:`kernel_wait.wait`，把那一页原样交回（``docs/explanation/design.rst`` 的“Agent 那扇门与
自己的页面”）。进程入口与 IPython 里的 ``Workbench.serve(app=…)`` 都用 :func:`create_app`。

按住（``POST /kernels/{name}/attend``）是在场的另一种踩法：连接开着就算一处在场。门与守护者同一个进程，连接的开始与断开
它当场知道，就向在场簿投“来了一位”“走了一位”（``docs/explanation/design.rst`` 的“在场”的“按住由门来翻译”）。
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from contextlib import aclosing, suppress
from pathlib import Path
from typing import Annotated, Any

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from hypermorph import CommandUnavailableError, ObjectHandle, ObjectNotFoundError, PythonClient, Runtime, RuntimeClosedError
from hypermorph.http.application import create_app as create_runtime_app
from pydantic import BaseModel, Field
from starlette.types import Receive, Scope, Send

from kernel_wait import waiting
from kernel_wait.names import PRESENCE_ID
from kernel_wait.presence import Arrived, Left

BROWSER = Path(__file__).with_name("browser")
"""页面工程的构建产物（``just web``）；不进 Git，构建以前不存在。"""

type Seconds = Annotated[float | None, Field(gt=0)]


class CellRequest(BaseModel):
    """``POST /kernels/{name}/cell`` 的请求体：字段与 :func:`kernel_wait.cell` 的参数同名。"""

    source: Annotated[str, Field(min_length=1)]
    full_output: bool = False
    watches: list[str] = []
    timeout: Seconds = None
    silence: Seconds = None


class LookRequest(BaseModel):
    """``POST /kernels/{name}/look`` 的请求体：字段与 :func:`kernel_wait.look` 的参数同名。"""

    source: Annotated[str, Field(min_length=1)]
    full_output: bool = False
    timeout: Seconds = None
    silence: Seconds = None


class WaitRequest(BaseModel):
    """``POST /kernels/{name}/wait`` 的请求体：字段与 :func:`kernel_wait.wait` 不给唤醒条件时的参数同名。"""

    watches: list[str] = []
    timeout: Seconds = None
    silence: Seconds = None


def create_app(runtime: Runtime, *, browser: Path = BROWSER) -> FastAPI:
    """为宿主的 Runtime 装配一个地址：对象协议、挂在 ``/inspector`` 的检查器、页面，三条交回醒来那一页的路由，与按住的路由。

    页面还没构建（``browser`` 不存在）时只是不挂 ``/`` 与 ``/assets``：协议、检查器与三条路由不必等页面。

    :param runtime: 守护者托在其中的 Runtime。
    :param browser: 页面构建产物的目录。
    """

    app = create_runtime_app(runtime)
    app.mount("/inspector", create_runtime_app(runtime, inspector=True), name="inspector")

    async def cell(name: str, body: CellRequest, request: Request) -> Response:
        """交一格并等，交回醒来那一页。"""

        def wait(handle: ObjectHandle[Any]) -> Awaitable[waiting.Wakeup]:
            return waiting.cell(
                handle, body.source, full_output=body.full_output, watches=body.watches, timeout=body.timeout, silence=body.silence
            )

        return await _page(runtime, request, name, wait)

    async def look(name: str, body: LookRequest, request: Request) -> Response:
        """看一眼并等，交回醒来那一页。"""

        def wait(handle: ObjectHandle[Any]) -> Awaitable[waiting.Wakeup]:
            return waiting.look(handle, body.source, full_output=body.full_output, timeout=body.timeout, silence=body.silence)

        return await _page(runtime, request, name, wait)

    async def keep_waiting(name: str, body: WaitRequest, request: Request) -> Response:
        """接着等主壳此刻的这一格或点名的监视，交回醒来那一页。"""

        def wait(handle: ObjectHandle[Any]) -> Awaitable[waiting.Wakeup]:
            return waiting.wait(
                handle,
                watches=body.watches,
                timeout=waiting.DEFAULT_SECONDS if body.timeout is None else body.timeout,
                silence=waiting.DEFAULT_SECONDS if body.silence is None else body.silence,
            )

        return await _page(runtime, request, name, wait)

    async def attend(name: str) -> Response:
        """按住：连接开着，这个 kernel 所在的一家就算有人在；断开就算走了。kernel 被回收时以 ended 结束。"""

        return await _attendance(runtime, name)

    # 组里的 kernel 身份带 /（a/build）：路径参数照对象协议的 {object_id:path} 收下整段。
    app.add_api_route("/kernels/{name:path}/cell", cell, methods=["POST"], response_class=PlainTextResponse)
    app.add_api_route("/kernels/{name:path}/look", look, methods=["POST"], response_class=PlainTextResponse)
    app.add_api_route("/kernels/{name:path}/wait", keep_waiting, methods=["POST"], response_class=PlainTextResponse)
    app.add_api_route("/kernels/{name:path}/attend", attend, methods=["POST"], response_class=PlainTextResponse)
    if browser.is_dir():
        # 构建以 /assets/ 为基础路径，入口页里的脚本与样式都从这里取。
        app.mount("/assets", StaticFiles(directory=browser), name="kernel-wait-assets")

        async def page() -> FileResponse:
            return FileResponse(browser / "index.html")

        app.add_api_route("/", page, methods=["GET"], include_in_schema=False)
    return app


async def _page(runtime: Runtime, request: Request, name: str, wait: Callable[[ObjectHandle[Any]], Awaitable[waiting.Wakeup]]) -> Response:
    """在门里替读的人等：取这个名字的 kernel，等它醒来，交回那一页；读的人走开，这次等待随之取消。

    交回的正文是那一页，响应头写着这一页是哪一格的、为什么醒（:func:`_page_headers`）：正文由 Python 画，读的人要
    对这页做对账的那几样（票号、槽、醒来的原因）只有画它的人知道，不该由读的人从正文里猜。
    """

    async with PythonClient.local(runtime) as client:
        try:
            handle = await client.get(name)
        except ObjectNotFoundError:
            handle = None
        # 守护者与看板也住在同一个目录里，它们没有格子可交。
        if handle is None or handle.descriptor.qualname != "Kernel":
            return PlainTextResponse(f"没有叫 {name} 的 kernel", status_code=404)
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


def _page_headers(woke: waiting.Wakeup) -> dict[str, str]:
    """这一页是什么：哪个槽、哪张票、为什么醒（``docs/reference/spec.rst`` 的“门”）。

    只在真的交回一页时带：404、409、422 交回的是一句原因，没有页。槽只有两种；一眼在 ``Wakeup`` 里叫 ``glance``，
    门这一侧的名字与三条路由一样（``cell``、``look``）。票号可以没有：接着等主壳的那一页没有票，一眼的那一页也没有
    （一眼不进历史，``kernel.py`` 的 ``look``）。
    """

    headers = {"X-Kernel-Wait-Slot": "look" if woke.slot == "glance" else "cell", "X-Kernel-Wait-Reason": woke.reason}
    if woke.ticket is not None:
        headers["X-Kernel-Wait-Ticket"] = woke.ticket
    return headers


async def _unless_gone(request: Request, wait: Callable[[], Awaitable[waiting.Wakeup]]) -> waiting.Wakeup | None:
    """运行 ``wait``；读的人先断开时取消它，交回 None。

    请求体已经读完，此后 ASGI 的 receive 只在连接断开时交回 ``http.disconnect``：服务器不会因为断开就取消普通路由，
    所以让等待与它赛跑。格子已经交出去，取消的只是这次等待。
    """

    woke: waiting.Wakeup | None = None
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


async def _attendance(runtime: Runtime, name: str) -> Response:
    """按住的入口：不是 kernel 回 404，正在回收回 409，其余交给 :class:`_Attending` 开着。"""

    async with PythonClient.local(runtime) as client:
        try:
            handle = await client.get(name)
        except ObjectNotFoundError:
            handle = None
        if handle is None or handle.descriptor.qualname != "Kernel":
            return PlainTextResponse(f"没有叫 {name} 的 kernel", status_code=404)
        if (await handle.snapshot()).to_dict()["status"] == "stopping":
            return PlainTextResponse(f"kernel {name} 正在回收，按不住", status_code=409)
    return _Attending(runtime, name)


class _Attending(Response):
    """按住的回应：``text/event-stream``，开头一条 ``attending``；kernel 被回收或不在了时一条 ``ended`` 写明原因，然后结束。

    来了一位与走了一位成对，所以按住的整段都在这一个任务里：先投“来了”，断开、ended 或出错时都在 ``finally`` 里投“走了”。
    不交给 ``StreamingResponse``：它不关闭正文的迭代器，ASGI 2.4 以上也不听断开，迭代器停在等待里时“走了”要等到它被回收。
    中间不写心跳：本机上按住的一方退出，连接随之关闭（design.rst 的“在场”的实测）。
    """

    def __init__(self, runtime: Runtime, name: str) -> None:
        super().__init__(status_code=200)
        # 回应开着就是按住，没有长度：Response 按空正文写下的 Content-Length 在这里不成立。
        self.raw_headers = [(b"content-type", b"text/event-stream; charset=utf-8"), (b"cache-control", b"no-cache")]
        self._runtime = runtime
        self._name = name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        del scope
        await send({"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers})
        # 每次按住一个自己的记号：走的时候只摘这一个，同名再开的新一生不受旧连接迟到的“走了”影响。
        token = uuid.uuid4().hex
        self._runtime.send(PRESENCE_ID, Arrived(self._name, token))
        try:
            async with anyio.create_task_group() as tasks:

                async def leave() -> None:
                    while (await receive())["type"] != "http.disconnect":
                        pass
                    tasks.cancel_scope.cancel()

                tasks.start_soon(leave)
                await send(_event("attending", f"按住 {self._name}：连接开着就算有人在，断开就算走了"))
                await send(_event("ended", await _until_gone(self._runtime, self._name)))
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                tasks.cancel_scope.cancel()
        finally:
            # kernel 已经结束（在场簿删了那一条）或守护者正在关：没有要摘的了。
            with suppress(ObjectNotFoundError, RuntimeClosedError):
                self._runtime.send(PRESENCE_ID, Left(self._name, token))


def _event(kind: str, data: str) -> dict[str, object]:
    return {"type": "http.response.body", "body": f"event: {kind}\ndata: {data}\n\n".encode(), "more_body": True}


async def _until_gone(runtime: Runtime, name: str) -> str:
    """等到这个 kernel 开始回收或对象结束，交回 ended 的原因。"""

    try:
        async with aclosing(runtime.views(name, lambda state: state["status"])) as statuses:
            async for status in statuses:
                if status == "stopping":
                    return f"kernel {name} 被回收了，按住随之结束"
    except ObjectNotFoundError:
        pass
    return f"kernel {name} 不在了，按住随之结束"
