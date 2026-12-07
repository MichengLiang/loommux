"""MCP 的工具表：只投管自己 kernel 的几样；``cell``、``look``、``wait`` 调观察者的同一组函数，交回同一页。

说明不在这里另写：instructions 是 ``kernel_wait`` 包的 docstring，工具描述是同名函数或 ``Kernel`` 同名命令的 docstring，
各自后面接 MCP 门自己的那几句（:ref:`说明：一份正文，各扇门各自读`）。只有 ``use`` 是这扇门自己的工具，它的说明写在这里。
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal, cast

import hypermorph
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from hypermorph import CommandUnavailableError, ObjectHandle, PythonClient, Runtime
from mcp.types import ContentBlock, ImageContent, TextContent
from pydantic import Field

import kernel_wait
from kernel_wait.contract import header, logs
from kernel_wait.contract.names import DAEMON_ID
from kernel_wait.door.lookup import NoKernelError, find_kernel
from kernel_wait.door.mcp.sessions import Default, Sessions
from kernel_wait.keeper.kernel import Kernel
from kernel_wait.observer import waiting
from kernel_wait.observer.conditions import main_shell_settled
from kernel_wait.observer.page import Wakeup

_log = logging.getLogger(__name__)

# Claude Code 把超过 50,000 字的工具结果存成文件，除非工具声明自己的上限（loommux 的 mcp/factory.py）：交回那一页的工具
# 声明 200,000 字，--full-output 的全文在这以内直接到模型眼前。
_PAGE_META = {"anthropic/maxResultSizeChars": 200_000}

# 设为默认就要等它启动好：申请以后的第一格不该被“还在启动”拒收。开机文件多时启动会久一些，这是等它的上限。
_START_SECONDS = 60

# interrupt、restart、recycle 共用的参数。在模块层：工具的注解由 pydantic 按模块的名字求值，函数里的局部名字它看不见。
_Which = Annotated[str | None, Field(description="kernel 的完整身份；不给时是会话的默认，要动子 kernel 一定写它")]

# 申请的写法：还没有默认时，与写了 cwd、parent 却没说要申请时，都照它说。
_APPLY = 'use(name="描述这次任务的一个短语", create=true)'

# MCP 门自己的那几句，接在正文后面：正文是 IPython 的样子（句柄与参数），这里说工具与它怎样对应，并点明交进去的格子就在
# IPython 里，正文里 Python 的写法在格子里照样用（:ref:`进了格子就是 IPython`）。
_OVERVIEW = """\
**经 MCP。**先 ``use``：申请一台新的（``create=true``；要开在你的项目里就写上 ``cwd``），或把一台已有的设为这个会话的
默认。会话记得默认：之后的工具不写 kernel 时都交给它，上下文压缩以后它也还在；``use()`` 不带参数，交回此刻的默认与它的
开场白。新申请的名字用描述这次任务的一个短语。

上面的 ``cell``、``look``、``wait``、``interrupt``、``restart``、``recycle`` 在这里各是一个工具。往别的 kernel 交一格、看一眼，
在格子头写 ``--kernel <父 kernel 的名字>/build``（完整的身份）：只管这一格，不改默认。回看旧格子、查状态、问守护者，都是
``look`` 一段 Python。

开子 kernel 有两条路：``use(name="build", create=true, parent=<默认那台的名字>)`` 一次办成，默认随之换到它；在默认那台的
格子里 ``await Kernels.create("build", parent=Kernels.name)``，默认不动。

进了格子就是 IPython：``cell`` 交进去的源码在那台 kernel 里跑，上面写在格子里的 Python 照样写：``watches``、``Outputs``、
``display()``，以及开子 kernel、等它、往别的 kernel 交一格的 ``Kernels`` 与 ``kernel_wait.cell``、``look``、``wait``（先
``import kernel_wait``；句柄由 ``Kernels.get``、``Kernels.create`` 交回）。工具是从外面进门的路；进了门，正文里 Python 的写法都
用得上。"""

_CELL = """\
**经 MCP。**这里只收一个参数 ``source``，说法都写在格子头里；不写 ``--kernel`` 时交给会话的默认（``use`` 设的那台）。
``--kernel`` 写哪台就交给哪台。上面格子里的写法（``watches.start``、``Kernels.create``、``await kernel_wait.wait(build)``）原样
写进 ``source``。"""

_LOOK = """\
**经 MCP。**这里只收一个参数 ``source``，说法都写在格子头里；不写 ``--kernel`` 时看会话的默认（``use`` 设的那台）。
``--kernel`` 写哪台就看哪台。``source`` 也是 IPython 源码，在子壳里跑：查变量、反射、``Outputs[n]`` 照写。"""

_WAIT = """\
**经 MCP。**``watches``、``timeout``、``silence`` 与格子头的 ``--watch``、``--wait``、``--silence`` 同义；``kernel`` 不写时
等会话的默认。按条件等（``until``、``on``）写在交进去的格子里：``import kernel_wait`` 以后
``await kernel_wait.wait(await Kernels.get("<完整身份>"), kernel_wait.is_idle)``。"""

_PRESS = "**经 MCP。**``kernel`` 写完整的身份，不写时是会话的默认。要动子 kernel，一定写它的完整身份。"

_RECYCLE = (
    "**经 MCP。**``kernel`` 写完整的身份；不写时收的是会话的默认那台，连同它组里的子 kernel。要收子 kernel，一定写它的完整身份。"
    "这里不收 ``seen``，回收是无条件的。回收的是默认的那一台时，之后要先 ``use`` 一台别的。"
)


def _told(body: object, door: str) -> str:
    """一份说明：正文（``body`` 的 docstring）接上这扇门自己的那几句。"""

    return f"{inspect.getdoc(body)}\n\n{door}"


def server(sessions: Sessions, runtime: Runtime) -> FastMCP:
    """工具表：只投管自己 kernel 的几样。

    输入的形状跟着写的是什么：写 Python 的只收一段文字，说法在格子头里；不写代码的给
    结构化参数（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。"""

    server = FastMCP("kernel-wait", instructions=_told(kernel_wait, _OVERVIEW))

    @server.tool
    async def use(
        name: Annotated[
            str | None,
            Field(
                description="kernel 的完整身份，子 kernel 写 <父 kernel 的名字>/build；新申请时用描述这次任务的一个短语；"
                "不给时交回此刻的默认与它的开场白"
            ),
        ] = None,
        create: Annotated[bool, Field(description="申请一台新的；名字已在用时拒收，不接上那台旧的")] = False,
        cwd: Annotated[
            str | None, Field(description="申请时的工作目录；要 kernel 开在你的项目里就写上，省略时取守护者此刻的工作目录")
        ] = None,
        parent: Annotated[str | None, Field(description="申请时放进哪个 kernel 的组：身份是 parent/name，随它回收")] = None,
    ) -> str:
        """声明这个会话用哪台 kernel：申请一台新的并设为默认，把一台已有的设为默认，或者换一台。

        之后 ``cell``、``look``、``wait``、``interrupt``、``restart``、``recycle`` 不写 kernel 时都交给它。交回时它已经启动好
        （至多等一分钟），接着就能交格子；交回这台 kernel 的开场白：Python 与 IPython 的版本、解释器、此刻的工作目录。
        
        如果是第一次使用，请创建一台新的kernel给自己哟。
        """

        # 写了申请时的工作目录或组，是一次没写全的申请：先拒，不当成别的问题来答。
        if not create and (cwd is not None or parent is not None):
            raise ToolError(f"cwd 与 parent 只在申请时说：申请写 {_APPLY}，再加上它们")
        if name is None:
            return await _mine(sessions, runtime)
        return await _use(sessions, runtime, name, create=create, cwd=cwd, parent=parent)

    @server.tool(meta=_PAGE_META, description=_told(waiting.cell, _CELL))
    async def cell(
        source: Annotated[str, Field(min_length=1, description="整格源码；交给谁、等多久都写在第一行的格子头里")],
    ) -> list[ContentBlock]:
        said = _header(source, "cell")
        return await _page(sessions, runtime, said.kernel, "cell", lambda handle: waiting.cell(handle, source))

    @server.tool(meta=_PAGE_META, description=_told(waiting.look, _LOOK))
    async def look(
        source: Annotated[str, Field(min_length=1, description="要看的代码；第一行可以是格子头")],
    ) -> list[ContentBlock]:
        said = _header(source, "look")
        return await _page(sessions, runtime, said.kernel, "look", lambda handle: waiting.look(handle, source))

    @server.tool(meta=_PAGE_META, description=_told(waiting.wait, _WAIT))
    async def wait(
        kernel: Annotated[str | None, Field(description=f"{header.option_help('--kernel')}；不写时是会话的默认")] = None,
        watches: Annotated[list[str], Field(description=header.option_help("--watch"))] = [],  # noqa: B006 - 工具参数的默认值，FastMCP 不改它
        # 名字随门上 wait 路由的请求体；它是观察者的闹钟，到点交回一页，不是取消（observer/waiting.py 同一个理由）。
        timeout: Annotated[float | None, Field(gt=0, description=header.option_help("--wait"))] = None,  # noqa: ASYNC109
        silence: Annotated[float | None, Field(gt=0, description=header.option_help("--silence"))] = None,
    ) -> list[ContentBlock]:
        return await _page(
            sessions,
            runtime,
            kernel,
            "wait",
            lambda handle: waiting.wait(
                handle,
                watches=watches,
                timeout=waiting.DEFAULT_SECONDS if timeout is None else timeout,
                silence=waiting.DEFAULT_SECONDS if silence is None else silence,
            ),
        )

    @server.tool(description=_told(Kernel.interrupt, _PRESS))
    async def interrupt(kernel: _Which = None) -> str:
        return await _press(sessions, runtime, kernel, "interrupt", "中断了 {name} 正在执行的那一格")

    @server.tool(description=_told(Kernel.restart, _PRESS))
    async def restart(kernel: _Which = None) -> str:
        return await _press(sessions, runtime, kernel, "restart", "{name} 在重启")

    @server.tool(description=_told(Kernel.recycle, _RECYCLE))
    async def recycle(kernel: _Which = None) -> str:
        return await _press(sessions, runtime, kernel, "recycle", "{name} 在回收")

    return server


class _UnreachedError(ToolError):
    """门上就拒了：没有这台、会话没有默认、默认的已经不在、格子头写错；``reason`` 是记进日志的代码。"""

    def __init__(self, message: str, *, kernel: str | None, reason: str) -> None:
        super().__init__(message)
        self.kernel = kernel
        self.reason = reason


async def _target(sessions: Sessions, client: PythonClient, kernel: str | None) -> ObjectHandle[Any]:
    """这次调用交给哪一台：写了名字就是它，没写用会话的默认。

    :raises _UnreachedError: 取不到那一台。
    """

    if kernel is not None:
        return await _kernel(client, kernel)
    session = sessions.caller()
    default = None if session is None else session.default
    if default is None:
        raise _UnreachedError("这个会话还没有默认，格子头也没写 --kernel：先 use", kernel=None, reason="no_default")
    gone = _UnreachedError(f"默认的那一台（{default.name}）已经不在了，先 use", kernel=default.name, reason="default_gone")
    try:
        handle = await find_kernel(client, default.name)
    except NoKernelError:
        raise gone from None
    if handle.descriptor.life != default.life:
        raise gone
    return handle


async def _page(
    sessions: Sessions,
    runtime: Runtime,
    kernel: str | None,
    kind: Literal["cell", "look", "wait"],
    wait: Callable[[ObjectHandle[Any]], Awaitable[Wakeup]],
) -> list[ContentBlock]:
    """交给那一台、等它醒来，交回按块的那一页（:ref:`取：各扇门各取所需`）；拒绝交回门交回的那句原因。

    字是文字块，图是图片块，bundle 里的 base64 原样、MIME 类型照抄，不缩不压。没有图时只有一个文字块，与路由交回的那一页逐字
    相同。注解写内容块的列表，FastMCP 就不另生成一份 ``structuredContent``：图的 base64 不交两遍。
    """

    # 工具在会话自己的任务里执行，不经门的中间件：观察者与命令里记的事件由这里说是 MCP。
    logs.DOOR.set("mcp")
    async with PythonClient.local(runtime) as client:
        try:
            handle = await _target(sessions, client, kernel)
        except _UnreachedError as unreached:
            waiting.refused_at_door(kind, unreached.kernel, unreached.reason, "mcp")
            raise
        try:
            woke = await wait(handle)
        except (CommandUnavailableError, ValueError) as refused:
            raise ToolError(str(refused)) from None
    return [
        TextContent(type="text", text=block) if isinstance(block, str) else ImageContent(type="image", data=block.data, mimeType=block.mime)
        for block in woke.blocks()
    ]


async def _press(sessions: Sessions, runtime: Runtime, kernel: str | None, command: str, done: str) -> str:
    # 工具在会话自己的任务里执行，不经门的中间件：按下的命令里记的事件由这里说是 MCP。
    logs.DOOR.set("mcp")
    async with PythonClient.local(runtime) as client:
        handle = await _target(sessions, client, kernel)
        try:
            await getattr(handle, command)()
        except CommandUnavailableError as refused:
            raise ToolError(str(refused)) from None
        return done.format(name=handle.descriptor.object_id)


async def _use(sessions: Sessions, runtime: Runtime, name: str, *, create: bool, cwd: str | None, parent: str | None) -> str:
    """申请或挑一台，设为这个会话的默认，等它启动好。要不要新申请由调用的一方说，这里不替它猜。"""

    session = sessions.caller()
    logs.DOOR.set("mcp")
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
            session.default = Default(name, handle.descriptor.life)
            sessions.settle(session)
            logs.event(_log, "mcp.default", session=session.key, kernel=name)
        if state["status"] in ("starting", "restarting"):
            # 等它启动好是这扇门自己的事，不是使用者的一次 wait：直接用 Hypermorph 的等，不记请求的结局。
            await hypermorph.wait(handle, main_shell_settled(), timeout=_START_SECONDS, silence=_START_SECONDS)
            state = await _state(handle)
        python = (await _state(await client.get(DAEMON_ID)))["python"]
    made = "申请了" if create else "设为默认："
    return _standing(made, name, state, python)


async def _mine(sessions: Sessions, runtime: Runtime) -> str:
    """不给名字的 ``use``：这个会话自己在哪，与换到它时说的是同一段（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。

    只说这个会话自己：接哪一台，名字随接它的理由一起到，守护者那一侧的名单不在这里说。"""

    logs.DOOR.set("mcp")
    session = sessions.caller()
    default = None if session is None else session.default
    if default is None:
        return f"还没有默认：申请一台，{_APPLY}；要开在你的项目里，写上 cwd。"
    async with PythonClient.local(runtime) as client:
        try:
            handle = await _target(sessions, client, None)
        except _UnreachedError as unreached:
            return str(unreached)
        state = await _state(handle)
        python = (await _state(await client.get(DAEMON_ID)))["python"]
    return _standing("默认：", default.name, state, python)


def _standing(made: str, name: str, state: dict[str, Any], python: str) -> str:
    return f"{made}{name}（{_status(state)}）。这个会话的 cell、look、wait 不写 --kernel 时交给它。\n\n{_opening(state, python)}"


def _opening(state: dict[str, Any], python: str) -> str:
    """换到一台 kernel 时说的开场白：人从 IPython 的开场白读到的，加上人因为在场就知道的（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。

    版本与工作目录是 kernel 对象的此刻，解释器是 ``daemon`` 对象上的常量：每一生都用守护者自己的解释器拉起。"""

    lines = [] if state["python"] is None else [f"Python {state['python']} · IPython {state['ipython']}"]
    lines.append(f"解释器    {python}")
    # 重启以后相对路径按起始目录算：此刻在别处时说出来。
    where = state["cwd"] if state["cwd"] == state["start_dir"] else f"{state['cwd']}（开在 {state['start_dir']}，重启回到那里）"
    lines.append(f"工作目录  {where}")
    return "\n".join(lines)


async def _state(handle: ObjectHandle[Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", (await handle.snapshot()).to_dict())


def _header(source: str, reader: header.Reader) -> header.Header:
    try:
        return header.read(source, reader)
    except header.HeaderError as wrong:
        # 读格子头是为了挑 kernel，还没交给观察者：门上拒的照样记一行这一类请求的结局。
        waiting.refused_at_door(reader, None, "header_syntax", "mcp")
        raise ToolError(str(wrong)) from None


async def _kernel(client: PythonClient, name: str) -> ObjectHandle[Any]:
    try:
        return await find_kernel(client, name)
    except NoKernelError as missing:
        raise _UnreachedError(str(missing), kernel=name, reason="missing") from None


def _status(state: dict[str, Any]) -> str:
    return state["status"] if state["error"] is None else f"{state['status']}：{state['error']}"
