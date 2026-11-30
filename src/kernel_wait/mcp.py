"""MCP 门：宿主只会说 MCP 的 Agent 管自己手上的 kernel，会话记得默认（``docs/explanation/design.rst`` 的“MCP 那扇门”）。

与命令行同一个思路：每样操作一个工具，``cell``、``look``、``wait`` 调门上路由调的同一组函数，交回同一页。不同只有两样：只投
Agent 手上要用的几样；会话记得默认，此后每次调用省掉它。

门在两处接进宿主，与 Hypermorph 的 ``McpProjection`` 同一个挂法：:meth:`McpDoor.app` 由 ``create_app`` 挂在 ``/mcp``；
:meth:`McpDoor.serving` 由守护者进入，会话管理随它开合。会话管理放在 ASGI 的 lifespan 里时，它的退出排在网络排空之后，开着的
``GET`` 流会让排空一直等下去（Hypermorph 的 ``http/server.py``）；由守护者进入，它在收 kernel 之前结束各个会话，松开它们的按住。

MCP 的包只在这里导入：命令行的入口与 kernel 的开机都不加载本模块。
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, cast

import anyio
from anyio.abc import TaskGroup
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from hypermorph import CommandUnavailableError, ObjectHandle, ObjectLife, ObjectNotFoundError, PythonClient, Runtime
from mcp.server.streamable_http_manager import DEFAULT_SESSION_IDLE_TIMEOUT
from pydantic import Field
from starlette.middleware import Middleware
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kernel_wait import header, waiting
from kernel_wait.attendance import attending, until_gone
from kernel_wait.http import NoKernelError, find_kernel
from kernel_wait.names import BOARD_ID, DAEMON_ID

__all__ = ["McpDoor"]

SESSION_HEADER = "mcp-session-id"

# Claude Code 把超过 50,000 字的工具结果存成文件，除非工具声明自己的上限（loommux 的 mcp/factory.py）：交回那一页的工具
# 声明 200,000 字，--full-output 的全文在这以内直接到模型眼前。
_PAGE_META = {"anthropic/maxResultSizeChars": 200_000}

# 设为默认就要等它启动好：申请以后的第一格不该被“还在启动”拒收。开机文件多时启动会久一些，这是等它的上限。
_START_SECONDS = 60

# interrupt、restart、recycle 共用的参数。在模块层：工具的注解由 pydantic 按模块的名字求值，函数里的局部名字它看不见。
_Which = Annotated[str | None, Field(description="kernel 的完整身份；不给时是会话的默认")]

_INSTRUCTIONS = """\
kernel-wait：管你自己的 IPython kernel。

先 use：申请一台（create=true），或把一台已有的设为这个会话的默认。之后 cell 交一格、look 看一眼、wait 接着等，
格子头不写 --kernel 时都交给默认的那一台；往子 kernel 交一格，在格子头写 --kernel 小汤/build。

交回的是醒来那一页：第一行写着是哪一格、用了多久、为什么醒。闹钟先响时那一格照常在跑，用 wait 接着等。
查状态、读旧输出都是看一眼：look 一段 Outputs[12][-40:]、一次反射、一行列表推导。

会话连着时，默认的那一台算有人在用。只看一眼别人的 kernel，写 --kernel，不设默认。"""


@dataclass(frozen=True)
class _Default:
    """会话的默认：名字与那一生。同名重开的新一台不是它（design.rst 的“会话记得默认”）。"""

    name: str
    # 打开着的对象总有一生；描述的类型为类与还没提交的打开留着 None。
    life: ObjectLife | None


@dataclass
class _Session:
    """门为一个 MCP 会话记的东西，钥匙是请求头 ``Mcp-Session-Id``。"""

    default: _Default | None = None
    # 这个会话此刻开着几条 GET 流、有几个请求在跑；都是 0 满 30 分钟，MCP 的会话管理丢掉它，门里这一条随之删。
    streams: int = 0
    requests: int = 0
    quiet_since: float = field(default_factory=time.monotonic)
    # 此刻替它按住的那一台，与结束这次按住的取消域。按住的那一台不在了，任务自己结束，这一项留着，免得流重开时再按。
    holding: tuple[_Default, anyio.CancelScope] | None = None


class McpDoor:
    """MCP 门：会话的默认、看会话的 ``GET`` 流按住默认的那一台，与几样工具。

    宿主造一个，同一个对象交给两边：``create_app(runtime, mcp=door)`` 把 :meth:`app` 挂在 ``/mcp``，
    ``daemon(…, mcp=door)`` 进入 :meth:`serving`。
    """

    def __init__(self) -> None:
        self._serving: ASGIApp | None = None
        self._runtime: Runtime | None = None
        self._tasks: TaskGroup | None = None
        self._sessions: dict[str, _Session] = {}

    async def app(self, scope: Scope, receive: Receive, send: Send) -> None:
        """挂在门上的 ASGI 应用；:meth:`serving` 进入期间回答，之外 HTTP 请求得到 503。

        挂载不转发 lifespan，直接当根应用运行时 lifespan 在这里直接完成：会话管理由 :meth:`serving` 持有。
        """

        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        serving = self._serving
        if serving is None:
            if scope["type"] == "http":
                await PlainTextResponse("kernel-wait 的 MCP 门还没开", status_code=503)(scope, receive, send)
            return
        await serving(scope, receive, send)

    @asynccontextmanager
    async def serving(self, runtime: Runtime) -> AsyncIterator[None]:
        """开始回答 MCP 请求；退出时先结束各个会话与它们的长流，再松开全部按住。

        守护者在打开它的对象之后、收 kernel 之前进入与退出。每次进入是一份新的 MCP 服务：此前的会话都不再认得。
        """

        if self._serving is not None:
            raise RuntimeError("kernel-wait 的 MCP 门已经在服务")
        server = _server(self, runtime)
        http = server.http_app(path="/", middleware=[Middleware(_Sessions, door=self)])
        async with anyio.create_task_group() as tasks:
            self._runtime, self._tasks = runtime, tasks
            tasks.start_soon(self._forget_idle, name="kernel-wait MCP sessions")
            try:
                async with http.lifespan(http):
                    self._serving = http
                    try:
                        yield
                    finally:
                        self._serving = None
            finally:
                # 会话管理已经结束了每条流；还在按的（守护者收尾时）在这里一起松开，“走了”都在收 kernel 之前投出。
                tasks.cancel_scope.cancel()
                self._sessions.clear()
                self._runtime = self._tasks = None

    def _session(self, key: str) -> _Session:
        return self._sessions.setdefault(key, _Session())

    def _caller(self) -> _Session | None:
        """这次工具调用所在的会话；不是经 HTTP 来的、没有会话 ID 时为 None。"""

        try:
            key = get_http_request().headers.get(SESSION_HEADER)
        except RuntimeError:
            return None
        return None if not key else self._session(key)

    def _settle(self, session: _Session) -> None:
        """按此刻的流与默认摆正这个会话的按住：流开着、有默认就按住默认的那一台；换了默认松开旧的、按住新的；流都合上就松开。"""

        wanted = session.default if session.streams and session.default is not None else None
        if session.holding is not None:
            if session.holding[0] == wanted:
                return
            session.holding[1].cancel()
            session.holding = None
        if wanted is None or self._tasks is None or self._runtime is None:
            return
        scope = anyio.CancelScope()
        session.holding = (wanted, scope)
        self._tasks.start_soon(_hold, self._runtime, wanted, scope)

    async def _forget_idle(self) -> None:
        """照 MCP 的会话管理丢掉会话的条件删门里的那一条：既没有请求在跑、也没有流开着，满 30 分钟。"""

        while True:
            await anyio.sleep(60)
            now = time.monotonic()
            for key, session in list(self._sessions.items()):
                if session.requests == 0 and now - session.quiet_since >= DEFAULT_SESSION_IDLE_TIMEOUT:
                    del self._sessions[key]


async def _hold(runtime: Runtime, target: _Default, scope: anyio.CancelScope) -> None:
    """替一个会话按住默认的那一台，直到被取消（流合上、换了默认、守护者收尾）或那一台结束。"""

    with scope:
        try:
            # 默认的那一台已经不是这一生（回收了、同名又开了一台）：不按别人的那一台。
            if runtime.describe(target.name).life != target.life:
                return
        except ObjectNotFoundError:
            return
        async with attending(runtime, target.name):
            await until_gone(runtime, target.name)


class _Sessions:
    """ASGI 那一层看每个带会话 ID 的请求：数在跑的请求；``GET`` 回应以 200 与 ``text/event-stream`` 开始算一条流开，结束算合。

    只依赖 MCP 规范（loommux 的 ``mcp/stream_presence.py`` 也这样看）。被拒的 ``GET``（不认得的会话、第二条并发的流）到不了
    200，不算。
    """

    def __init__(self, app: ASGIApp, door: McpDoor) -> None:
        self.app = app
        self.door = door

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        key = _session_key(scope)
        if key is None:
            await self.app(scope, receive, send)
            return
        session = self.door._session(key)
        session.requests += 1
        opened = False

        async def observed(message: Message) -> None:
            nonlocal opened
            if scope["method"] == "GET" and not opened and _opens_event_stream(message):
                opened = True
                session.streams += 1
                self.door._settle(session)
            await send(message)

        try:
            await self.app(scope, receive, observed)
        finally:
            session.requests -= 1
            session.quiet_since = time.monotonic()
            if opened:
                session.streams -= 1
                self.door._settle(session)


def _session_key(scope: Scope) -> str | None:
    if scope["type"] != "http":
        return None
    for name, value in scope["headers"]:
        if name == SESSION_HEADER.encode():
            return value.decode("latin-1") or None
    return None


def _opens_event_stream(message: Message) -> bool:
    if message["type"] != "http.response.start" or message["status"] != 200:
        return False
    return any(
        name == b"content-type" and value.split(b";")[0].strip() == b"text/event-stream" for name, value in message.get("headers", [])
    )


def _server(door: McpDoor, runtime: Runtime) -> FastMCP:
    """工具表：只投管自己 kernel 的几样。输入的形状跟着写的是什么：写 Python 的只收一段文字，说法在格子头里；不写代码的给
    结构化参数（design.rst 的“MCP 那扇门”）。"""

    server = FastMCP("kernel-wait", instructions=_INSTRUCTIONS)

    @server.tool
    async def use(
        name: Annotated[
            str | None, Field(description="kernel 的完整身份，子 kernel 写 小汤/build；不给时交回此刻的默认与守护者有哪些 kernel")
        ] = None,
        create: Annotated[bool, Field(description="申请一台新的；名字已在用时拒收，不接上那台旧的")] = False,
        cwd: Annotated[str | None, Field(description="申请时的工作目录；省略时取守护者此刻的工作目录")] = None,
        parent: Annotated[str | None, Field(description="申请时放进哪个 kernel 的组：身份是 parent/name，随它回收")] = None,
    ) -> str:
        """声明这个会话用哪台 kernel：申请一台新的并设为默认，把一台已有的设为默认，或者换一台。

        之后 cell、look、wait、interrupt、restart、recycle 不写 kernel 时都交给它；会话连着时，它算有人在用。换默认只换
        指向，什么都不回收。设为默认时等它启动好（至多一分钟）。
        """

        if name is None:
            return await _listing(door, runtime)
        if not create and (cwd is not None or parent is not None):
            raise ToolError("cwd 与 parent 只在申请时说：要新申请写 create=true")
        return await _use(door, runtime, name, create=create, cwd=cwd, parent=parent)

    @server.tool(meta=_PAGE_META)
    async def cell(
        source: Annotated[str, Field(min_length=1, description="整格源码；交给谁、等多久都写在第一行的格子头里")],
    ) -> str:
        """交一格，再等它结束，交回醒来那一页。

        第一行可以是格子头，说这一格的约定与等它的说法：

            %%kernel_wait [--kernel NAME] [--full-output] [--wait SECONDS] [--silence SECONDS] [--watch NAME]...

        不写 --kernel 时交给会话的默认。闹钟先响时这一格照常在跑，用 wait 接着等。kernel 正忙时拒收，原因写着正在执行哪一格。
        """

        said = _header(source, "cell")
        return await _page(door, runtime, said.kernel, lambda handle: waiting.cell(handle, source))

    @server.tool(meta=_PAGE_META)
    async def look(
        source: Annotated[str, Field(min_length=1, description="要看的代码；第一行可以是格子头")],
    ) -> str:
        """看一眼：在 kernel 的子壳里执行一段，不进历史，前台正忙着照样能看；交回醒来那一页。

        查状态、读旧输出都用它，例如 Outputs[12][-40:]。第一行可以是格子头（不认 --watch）：

            %%kernel_wait [--kernel NAME] [--full-output] [--wait SECONDS] [--silence SECONDS]
        """

        said = _header(source, "look")
        return await _page(door, runtime, said.kernel, lambda handle: waiting.look(handle, source))

    @server.tool(meta=_PAGE_META)
    async def wait(
        kernel: Annotated[str | None, Field(description=header.option_help("--kernel"))] = None,
        watches: Annotated[list[str], Field(description=header.option_help("--watch"))] = [],  # noqa: B006 - 工具参数的默认值，FastMCP 不改它
        # 名字随门上 wait 路由的请求体；它是观察者的闹钟，到点交回一页，不是取消（waiting.py 同一个理由）。
        timeout: Annotated[float | None, Field(gt=0, description=header.option_help("--wait"))] = None,  # noqa: ASYNC109
        silence: Annotated[float | None, Field(gt=0, description=header.option_help("--silence"))] = None,
    ) -> str:
        """接着等：默认等主壳此刻的这一格结束，点名监视就等监视；交回醒来那一页。"""

        return await _page(
            door,
            runtime,
            kernel,
            lambda handle: waiting.wait(
                handle,
                watches=watches,
                timeout=waiting.DEFAULT_SECONDS if timeout is None else timeout,
                silence=waiting.DEFAULT_SECONDS if silence is None else silence,
            ),
        )

    @server.tool
    async def interrupt(kernel: _Which = None) -> str:
        """中断正在执行的那一格：只对 kernel 进程发 SIGINT，监视与它们起的子进程照常运行。"""

        return await _press(door, runtime, kernel, "interrupt", "中断了 {name} 正在执行的那一格")

    @server.tool
    async def restart(kernel: _Which = None) -> str:
        """重启 kernel：变量与监视随旧进程消失，开机文件重新执行；默认仍指着它。"""

        return await _press(door, runtime, kernel, "restart", "{name} 在重启")

    @server.tool
    async def recycle(kernel: _Which = None) -> str:
        """回收 kernel：收掉它与它的子 kernel。回收的是默认的那一台时，之后要先 use 一台别的。"""

        return await _press(door, runtime, kernel, "recycle", "{name} 在回收")

    return server


async def _target(door: McpDoor, client: PythonClient, kernel: str | None) -> ObjectHandle[Any]:
    """这次调用交给哪一台：写了名字就是它，没写用会话的默认。"""

    if kernel is not None:
        return await _kernel(client, kernel)
    session = door._caller()
    default = None if session is None else session.default
    if default is None:
        raise ToolError("这个会话还没有默认，格子头也没写 --kernel：先 use")
    gone = ToolError(f"默认的那一台（{default.name}）已经不在了，先 use")
    try:
        handle = await find_kernel(client, default.name)
    except NoKernelError:
        raise gone from None
    if handle.descriptor.life != default.life:
        raise gone
    return handle


async def _page(door: McpDoor, runtime: Runtime, kernel: str | None, wait: Callable[[ObjectHandle[Any]], Awaitable[waiting.Wakeup]]) -> str:
    """交给那一台、等它醒来，交回那一页；拒绝交回门交回的那句原因。"""

    async with PythonClient.local(runtime) as client:
        handle = await _target(door, client, kernel)
        try:
            return repr(await wait(handle))
        except (CommandUnavailableError, ValueError) as refused:
            raise ToolError(str(refused)) from None


async def _press(door: McpDoor, runtime: Runtime, kernel: str | None, command: str, done: str) -> str:
    async with PythonClient.local(runtime) as client:
        handle = await _target(door, client, kernel)
        try:
            await getattr(handle, command)()
        except CommandUnavailableError as refused:
            raise ToolError(str(refused)) from None
        return done.format(name=handle.descriptor.object_id)


async def _use(door: McpDoor, runtime: Runtime, name: str, *, create: bool, cwd: str | None, parent: str | None) -> str:
    """申请或挑一台，设为这个会话的默认，等它启动好。要不要新申请由调用的一方说，这里不替它猜。"""

    session = door._caller()
    async with PythonClient.local(runtime) as client:
        if create:
            try:
                await (await client.get(DAEMON_ID)).create(name, cwd=cwd, parent=parent)
            except ValueError as refused:
                raise ToolError(str(refused)) from None
            name = name if parent is None else f"{parent}/{name}"
        handle = await _kernel(client, name)
        state = await _state(handle)
        if state["status"] == "stopping":
            raise ToolError(f"kernel {name} 正在回收，设不成默认")
        if session is not None:
            session.default = _Default(name, handle.descriptor.life)
            door._settle(session)
        if state["status"] in ("starting", "restarting"):
            await waiting.wait(handle, timeout=_START_SECONDS, silence=_START_SECONDS)
            state = await _state(handle)
    made = "申请了" if create else "设为默认："
    return f"{made}{name}（{_status(state)}，{state['cwd']}）。这个会话的 cell、look、wait 不写 --kernel 时交给它。"


async def _state(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", (await handle.snapshot()).to_dict())


def _header(source: str, reader: header.Reader) -> header.Header:
    try:
        return header.read(source, reader)
    except header.HeaderError as wrong:
        raise ToolError(str(wrong)) from None


async def _kernel(client: PythonClient, name: str) -> ObjectHandle[Any]:
    try:
        return await find_kernel(client, name)
    except NoKernelError as missing:
        raise ToolError(str(missing)) from None


def _status(state: dict[str, Any]) -> str:
    return state["status"] if state["error"] is None else f"{state['status']}：{state['error']}"


async def _listing(door: McpDoor, runtime: Runtime) -> str:
    """此刻的默认，与守护者有哪些 kernel：名字、状态、工作目录、最后操作。"""

    session = door._caller()
    default = None if session is None or session.default is None else session.default.name
    lines = [f"默认：{default}" if default is not None else "默认：还没有，先 use 一台", "守护者此刻的 kernel："]
    async with PythonClient.local(runtime) as client:
        rows = (await _state(await client.get(BOARD_ID)))["kernels"]
        for name in sorted(rows):
            try:
                state = await _state(await client.get(name))
            except ObjectNotFoundError:
                continue
            touched = state["touched"].astimezone().strftime("%m-%d %H:%M")
            lines.append(f"  {name}  {_status(state)}  {state['cwd']}  最后操作 {touched}")
    if not rows:
        lines.append("  （没有）")
    return "\n".join(lines)
