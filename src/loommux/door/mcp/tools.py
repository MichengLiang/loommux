"""MCP 的工具表：只投管自己 kernel 的几样；``cell``、``look``、``wait`` 调观察者的同一组函数，交回同一页。

说明不在这里另写：instructions 是 ``loommux`` 包的 docstring，工具描述是同名函数或 ``Kernel`` 同名命令的 docstring，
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
from fastmcp.tools import ToolResult
from hypermorph import CommandUnavailableError, ObjectHandle, ObjectNotFoundError, PythonClient, Runtime
from mcp.types import ContentBlock, ImageContent, TextContent
from pydantic import Field

import loommux
from loommux.contract import header, logs
from loommux.contract.names import DAEMON_ID, kernel_id_problem, within
from loommux.door.leaving import unless_gone
from loommux.door.lookup import NoKernelError, find_kernel
from loommux.door.mcp.sessions import Sessions, caller_gone
from loommux.keeper.kernel_object.kernel import Kernel
from loommux.observer import waiting
from loommux.observer.conditions import main_shell_settled
from loommux.observer.page import Wakeup

_log = logging.getLogger(__name__)

# Claude Code 把超过 50,000 字的工具结果存成文件，除非工具声明自己的上限（loommux 0.4 的 mcp/factory.py）：交回那一页的工具
# 声明 200,000 字，--full-output 的全文在这以内直接到模型眼前。
_PAGE_META = {"anthropic/maxResultSizeChars": 200_000}

# use 交回的号也放进结果的 _meta：那一页的人话是给模型读的，驱动 MCP 的程序要的是号本身，不该从人话里抠。_meta 是 MCP
# 留给客户端的，模型看不见，人话一字不变（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
KERNEL_META = "loommux/kernel"

# 设为默认就要等它启动好：申请以后的第一格不该被“还在启动”拒收。开机文件多时启动会久一些，这是等它的上限。
_START_SECONDS = 60

# interrupt、restart、recycle 共用的参数。在模块层：工具的注解由 pydantic 按模块的名字求值，函数里的局部名字它看不见。
_Which = Annotated[str | None, Field(description="kernel 的号，组里的写完整的号（7/2）；不给时是会话的默认，要动子 kernel 一定写它")]

# cell、look、wait 共用的参数：名字随观察者的同名函数，说明取自格子头的选项表，同一件事两种写法说的是同一句。
_Kernel = Annotated[str | None, Field(description=f"{header.option_help('--kernel')}；不写时是会话的默认")]
_Watches = Annotated[list[str], Field(description=header.option_help("--watch"))]
_DoneWithin = Annotated[float | None, Field(gt=0, description=header.option_help("--done-within"))]
_LongestQuiet = Annotated[float | None, Field(gt=0, description=header.option_help("--longest-quiet"))]
_FullOutput = Annotated[bool, Field(description=header.option_help("--full-output"))]

# 申请的写法：还没有默认时，与写了 cwd、parent 却没说要申请时，都照它说。
_APPLY = 'use(create=true, description="这台 kernel 在做什么，一行")'

# 改一台的描述的写法：只写了描述、没写号也没说申请时，与申请的写法一起说。
_DESCRIBE = 'use(kernel="7", description="它此后在做什么，一行")（它同时设为这个会话的默认）'

# MCP 门自己的那几句，接在正文后面：正文是 IPython 的样子（句柄与参数），这里说工具与它怎样对应，并点明交进去的格子就在
# IPython 里，正文里 Python 的写法在格子里照样用（:ref:`进了格子就是 IPython`）。
_OVERVIEW = """\
**经 MCP。**先 ``use``：申请一台新的（``create=true``，``description`` 一行写它在做什么；要开在你的项目里就写上 ``cwd``），
守护者发给它一个号；或把一台已有的设为这个会话的默认（``kernel`` 写它的号）。会话记得默认：之后的工具不写 kernel 时都交给它，
上下文压缩以后它也还在；``use()`` 不带参数，交回此刻的默认、它的描述与开场白。

上面的 ``cell``、``look``、``wait``、``interrupt``、``restart``、``recycle`` 在这里各是一个工具。往别的 kernel 交一格、看一眼，
``kernel`` 写它的号（组里的写完整的号，``7/2``）：只管这一次，不改默认。回看旧格子、查状态、问守护者，都是 ``look`` 一段 Python。

开子 kernel 有两条路：``use(create=true, description="跑测试", parent=<默认那台的号>)`` 一次办成，默认随之换到它；在默认那台的
格子里 ``await Kernels.create("跑测试", parent=Kernels.id)``，默认不动。

进了格子就是 IPython：``cell`` 交进去的源码在那台 kernel 里跑，上面写在格子里的 Python 照样写：``watches``、``Out``、
``display()``，以及开子 kernel、等它、往别的 kernel 交一格的 ``Kernels`` 与 ``loommux.cell``、``look``、``wait``（先
``import loommux``；句柄由 ``Kernels.get``、``Kernels.create`` 交回）。工具是从外面进门的路；进了门，正文里 Python 的写法都
用得上。"""

_CELL = """\
**经 MCP。**格子头的几样，这里直接写成参数：``--done-within`` 是 ``done_within``，``--longest-quiet`` 是 ``longest_quiet``，
``--watch`` 是 ``watches``，``kernel``、``full_output`` 同名。写在第一行也认，两处都写时以参数为准，只有 ``kernel`` 两处要指同一台。``kernel`` 不写时交给会话的默认
（``use`` 设的那台）。

上面格子里的写法（``watches.start``、``Kernels.create``、``await loommux.wait(build)``）原样写进 ``source``。"""

_LOOK = """\
**经 MCP。**格子头的几样，这里直接写成参数：``--done-within`` 是 ``done_within``，``--longest-quiet`` 是 ``longest_quiet``，
``kernel``、``full_output`` 同名。写在第一行也认，
两处都写时以参数为准，只有 ``kernel`` 两处要指同一台。``kernel`` 不写时看会话的默认（``use`` 设的那台）。

``source`` 也是 IPython 源码，在子壳里跑：查变量、反射、``Out[n]`` 照写。"""

_WAIT = """\
**经 MCP。**``watches``、``done_within``、``longest_quiet`` 与格子头的 ``--watch``、``--done-within``、``--longest-quiet`` 同义；``kernel`` 不写时
等会话的默认。按条件等（``until``、``on``）写在交进去的格子里：``import loommux`` 以后
``await loommux.wait(await Kernels.get("<号>"), loommux.is_idle)``。"""

_PRESS = "**经 MCP。**``kernel`` 写号，不写时是会话的默认。要动子 kernel，一定写它完整的号。"

_RESTART = _PRESS + "这里等新的一生启动好再交回（至多一分钟），交回与 ``use`` 同一段：重启了哪一台、它此刻的状态与开场白，接着就能交格子。"

_RECYCLE = (
    "**经 MCP。**``kernel`` 写号；不写时收的是会话的默认那台，连同它组里的子 kernel。要收子 kernel，一定写它完整的号。"
    "这里不收 ``seen``，回收是无条件的。等它连同组里的子 kernel 都结束再交回，说出回收了哪几台。回收的是默认的那一台时，"
    "之后要先 ``use`` 一台别的。"
)


def _told(body: object, door: str) -> str:
    """一份说明：正文（``body`` 的 docstring）接上这扇门自己的那几句。"""

    return f"{inspect.getdoc(body)}\n\n{door}"


def server(sessions: Sessions, runtime: Runtime) -> FastMCP:
    """工具表：只投管自己 kernel 的几样。

    源码一个参数，说给工具的话各一个参数，名字与门上的路由相同；源码第一行的格子头照样认
    （:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。"""

    server = FastMCP("loommux", instructions=_told(loommux, _OVERVIEW))

    @server.tool
    async def use(
        kernel: Annotated[
            str | None,
            Field(description="设为默认的那台 kernel 的号，组里的写完整的号（7/2）；申请时不写，号由守护者发"),
        ] = None,
        create: Annotated[bool, Field(description="申请一台新的，同时写 description；守护者发给它一个号")] = False,
        description: Annotated[
            str | None, Field(description="这台 kernel 此后在做什么，一行：申请时必填；接一台已有的时写了，就改它的描述")
        ] = None,
        cwd: Annotated[
            str | None, Field(description="申请时的工作目录；要 kernel 开在你的项目里就写上，省略时取守护者此刻的工作目录")
        ] = None,
        parent: Annotated[
            str | None, Field(description="申请时放进哪个 kernel 的组，写它的号：孩子的号在它名下另起（7 的孩子是 7/1），随它回收")
        ] = None,
    ) -> ToolResult:
        """声明这个会话用哪台 kernel：申请一台新的，或者接上一台已有的，设为默认。

        之后 ``cell``、``look``、``wait``、``interrupt``、``restart``、``recycle`` 不写 kernel 时都交给它。交回时它已经启动好
        （至多等一分钟），接着就能交格子；交回这台 kernel 的号、描述与开场白：Python 与 IPython 的版本、解释器、此刻的工作目录。

        任务变了，改一句描述：``use(kernel=<它的号>, description="…")``，或在格子里 ``await Kernels.set_description("…")``。
        看板、页面与这里的开场白读到的都是这一句。

        如果是第一次使用，请创建一台新的kernel给自己哟。之后一个会话从头到尾用这一台，它不在了才再申请：换了任务，改一句描述；
        想要干净的，``restart``；它还要留着、另要一块地方，开子 kernel。
        """

        _check_use(kernel, create=create, description=description, cwd=cwd, parent=parent)
        if create:
            return await _use(sessions, runtime, None, description=description, cwd=cwd, parent=parent)
        if kernel is None:
            return await _mine(sessions, runtime)
        return await _use(sessions, runtime, kernel, description=description)

    @server.tool(meta=_PAGE_META, description=_told(waiting.cell, _CELL))
    async def cell(
        source: Annotated[str, Field(min_length=1, description="整格源码")],
        kernel: _Kernel = None,
        # 名字随门上路由的请求体；它是交格子的人的预估，到点交回一页，不是取消（observer/waiting.py 同一个理由）。
        done_within: _DoneWithin = None,
        longest_quiet: _LongestQuiet = None,
        full_output: _FullOutput = False,
        watches: _Watches = [],  # noqa: B006 - 工具参数的默认值，FastMCP 不改它
    ) -> list[ContentBlock]:
        return await _page(
            sessions,
            runtime,
            _named(source, "cell", kernel),
            "cell",
            lambda handle: waiting.cell(
                handle, source, full_output=full_output, watches=watches, done_within=done_within, longest_quiet=longest_quiet
            ),
        )

    @server.tool(meta=_PAGE_META, description=_told(waiting.look, _LOOK))
    async def look(
        source: Annotated[str, Field(min_length=1, description="要看的代码")],
        kernel: _Kernel = None,
        done_within: _DoneWithin = None,
        longest_quiet: _LongestQuiet = None,
        full_output: _FullOutput = False,
    ) -> list[ContentBlock]:
        return await _page(
            sessions,
            runtime,
            _named(source, "look", kernel),
            "look",
            lambda handle: waiting.look(handle, source, full_output=full_output, done_within=done_within, longest_quiet=longest_quiet),
        )

    @server.tool(meta=_PAGE_META, description=_told(waiting.wait, _WAIT))
    async def wait(
        kernel: _Kernel = None,
        watches: _Watches = [],  # noqa: B006 - 同 cell
        done_within: _DoneWithin = None,
        longest_quiet: _LongestQuiet = None,
    ) -> list[ContentBlock]:
        return await _page(
            sessions,
            runtime,
            kernel,
            "wait",
            lambda handle: waiting.wait(handle, watches=watches, done_within=done_within, longest_quiet=longest_quiet),
        )

    @server.tool(description=_told(Kernel.interrupt, _PRESS))
    async def interrupt(kernel: _Which = None) -> str:
        return await _press(sessions, runtime, kernel, "interrupt", "中断了 {kernel} 正在执行的那一格")

    @server.tool(description=_told(Kernel.restart, _RESTART))
    async def restart(kernel: _Which = None) -> ToolResult:
        return await _restart(sessions, runtime, kernel)

    @server.tool(description=_told(Kernel.recycle, _RECYCLE))
    async def recycle(kernel: _Which = None) -> str:
        return await _recycle(sessions, runtime, kernel)

    return server


class _UnreachedError(ToolError):
    """门上就拒了：没有这台、会话没有默认、默认的已经不在、格子头写错；``reason`` 是记进日志的代码。"""

    def __init__(self, message: str, *, kernel: str | None, reason: str) -> None:
        super().__init__(message)
        self.kernel = kernel
        self.reason = reason


def _check_use(kernel: str | None, *, create: bool, description: str | None, cwd: str | None, parent: str | None) -> None:
    """``use`` 的几样说法放在一起成不成一句话；不成就拒，说出该怎样写。要不要新申请由调用的一方说，这里不替它猜。"""

    if create:
        if kernel is not None:
            raise ToolError(f"申请时不写 kernel：号由守护者发，交回的第一句就是它。申请写 {_APPLY}")
        if description is None:
            raise ToolError(f"申请要写这台 kernel 在做什么：{_APPLY}")
    # 写了申请时才说的几样，是一次没写全的申请：先拒，不当成别的问题来答。
    elif cwd is not None or parent is not None:
        raise ToolError(f"cwd 与 parent 只在申请时说：申请写 {_APPLY}，再加上它们")
    # 只写描述：可能是漏了 create 的申请，也可能是想改一台的描述；改哪一台要写出号，不悄悄改默认那一台。
    elif kernel is None and description is not None:
        raise ToolError(f"只写了描述：申请一台新的写 {_APPLY}；改一台的描述写 {_DESCRIBE}")


async def _target(sessions: Sessions, client: PythonClient, kernel: str | None) -> ObjectHandle[Any]:
    """这次调用交给哪一台：写了号就是它，没写用会话的默认。

    :raises _UnreachedError: 取不到那一台。
    """

    if kernel is not None:
        return await _kernel(client, kernel)
    session = sessions.caller()
    default = None if session is None else session.default
    if default is None:
        raise _UnreachedError("这个会话还没有默认，也没写 kernel：先 use", kernel=None, reason="no_default")
    try:
        return await find_kernel(client, default)
    except NoKernelError:
        raise _UnreachedError(f"默认的那一台（{default}）已经不在了，先 use", kernel=default, reason="default_gone") from None


async def _page(
    sessions: Sessions,
    runtime: Runtime,
    kernel: str | None,
    kind: Literal["cell", "look", "wait"],
    wait: Callable[[ObjectHandle[Any]], Awaitable[Wakeup]],
) -> list[ContentBlock]:
    """交给那一台、等它醒来，交回按块的那一页（:ref:`取：各扇门各取所需`）；拒绝交回门交回的那句原因。调它的人断开，这次等待随之取消。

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
            woke = await unless_gone(caller_gone, lambda: wait(handle))
        except (CommandUnavailableError, ValueError) as refused:
            raise ToolError(str(refused)) from None
    if woke is None:
        # 调它的人已经断开了，这份回答没人收。
        return []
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
        return done.format(kernel=handle.descriptor.object_id)


async def _restart(sessions: Sessions, runtime: Runtime, kernel: str | None) -> ToolResult:
    """重启，等新的一生启动好，交回与 ``use`` 同一段。

    重启换的是一生，源码重新导入、工作目录回到起始目录，开场白再说一遍（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
    """

    logs.DOOR.set("mcp")
    async with PythonClient.local(runtime) as client:
        handle = await _target(sessions, client, kernel)
        name = cast("str", handle.descriptor.object_id)
        try:
            await handle.restart()
        except CommandUnavailableError as refused:
            raise ToolError(str(refused)) from None
        # 与 use 等启动好同一段：门自己的等，不记成使用者的一次请求。
        await hypermorph.wait(handle, main_shell_settled(), timeout=_START_SECONDS, silence=_START_SECONDS)
        state = await _state(handle)
        python = (await _state(await client.get(DAEMON_ID)))["python"]
    if state["status"] == "restarting":
        return _said(f"{name} 还在重启 · 等满 {_START_SECONDS} s：接着 wait，醒来就能交格子", name)
    return _standing("重启了 ", name, state, python, then="")


async def _recycle(sessions: Sessions, runtime: Runtime, kernel: str | None) -> str:
    """回收，等它连同组里的子 kernel 都结束，说出回收了哪几台；回收的是这个会话的默认（或默认在这个组里）时接着说先 ``use``。"""

    logs.DOOR.set("mcp")
    session = sessions.caller()
    async with PythonClient.local(runtime) as client:
        handle = await _target(sessions, client, kernel)
        name = cast("str", handle.descriptor.object_id)
        # 孩子在按下以前取好句柄：守护者连带收它们，与父亲一起走，按下以后再取可能就找不到了。
        opened = [described.object_id for described in await client.objects()]
        group = [
            (child, await client.get(child))
            for child in opened
            if child is not None and child != name and kernel_id_problem(child) is None and within(child, name)
        ]
        try:
            await handle.recycle()
        except CommandUnavailableError as refused:
            raise ToolError(str(refused)) from None
        if not await _ended(handle):
            return f"{name} 还在回收 · 等满 {_START_SECONDS} s"
        gone = [child for child, child_handle in group if await _ended(child_handle)]
    said = f"回收了 {name}" + (f"（连同 {'、'.join(gone)}）" if gone else "")
    if session is not None and session.default is not None and within(session.default, name):
        said += "。这个会话的默认没有了：之后先 use"
    return said


async def _ended(handle: ObjectHandle[Any]) -> bool:
    """等这个对象结束，至多 ``_START_SECONDS``；结束了为真。"""

    try:
        # 不给 until：只在对象结束（或到点）时醒来。
        return (await hypermorph.wait(handle, timeout=_START_SECONDS)).reason == "ended"
    except ObjectNotFoundError:
        # 回收只要零点几秒：开始等以前它可能已经离开目录了。
        return True


async def _use(
    sessions: Sessions,
    runtime: Runtime,
    kernel: str | None,
    *,
    description: str | None = None,
    cwd: str | None = None,
    parent: str | None = None,
) -> ToolResult:
    """申请（``kernel`` 为 None，号由守护者发）或挑一台，设为这个会话的默认，等它启动好。要不要新申请由调用的一方说，这里不替它猜。

    挑一台时写了 ``description``，就照 kernel 的 ``set_description`` 改它：描述在 ``use`` 里读作“这一台此后的描述”。
    """

    session = sessions.caller()
    logs.DOOR.set("mcp")
    async with PythonClient.local(runtime) as client:
        applying = kernel is None
        if kernel is None:
            try:
                kernel = cast("str", await (await client.get(DAEMON_ID)).create(description, cwd=cwd, parent=parent))
            except ValueError as refused:
                raise ToolError(str(refused)) from None
        handle = await _kernel(client, kernel)
        state = await _state(handle)
        if state["status"] == "stopping":
            raise ToolError(f"kernel {kernel} 正在回收，设不成默认")
        if not applying and description is not None:
            # 先改描述再设默认：描述写得不合规矩被拒时，默认也不换，这一次什么都没发生。
            try:
                await handle.set_description(description)
            except ValueError as refused:
                raise ToolError(str(refused)) from None
            state = await _state(handle)
        if session is not None:
            session.default = kernel
            sessions.settle(session)
            logs.event(_log, "mcp.default", session=session.key, kernel=kernel)
        if state["status"] in ("starting", "restarting"):
            # 等它启动好是这扇门自己的事，不是使用者的一次 wait：直接用 Hypermorph 的等，不记请求的结局。
            await hypermorph.wait(handle, main_shell_settled(), timeout=_START_SECONDS, silence=_START_SECONDS)
            state = await _state(handle)
        python = (await _state(await client.get(DAEMON_ID)))["python"]
    return _standing("申请了 " if applying else "设为默认 ", kernel, state, python)


async def _mine(sessions: Sessions, runtime: Runtime) -> ToolResult:
    """什么都不写的 ``use``：这个会话自己在哪，与换到它时说的是同一段（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。

    只说这个会话自己：接哪一台，号随接它的理由一起到，守护者那一侧的名单不在这里说。"""

    logs.DOOR.set("mcp")
    session = sessions.caller()
    default = None if session is None else session.default
    if default is None:
        return _said(f"还没有默认：申请一台，{_APPLY}；要开在你的项目里，写上 cwd。")
    async with PythonClient.local(runtime) as client:
        try:
            handle = await _target(sessions, client, None)
        except _UnreachedError as unreached:
            return _said(str(unreached))
        state = await _state(handle)
        python = (await _state(await client.get(DAEMON_ID)))["python"]
    return _standing("默认 ", default, state, python)


def _standing(
    made: str, kernel: str, state: dict[str, Any], python: str, *, then: str = "这个会话的 cell、look、wait 不写 kernel 时交给它。"
) -> ToolResult:
    # 第一句带着描述：上下文压缩以后，Agent 最要知道的就是手上这台在做什么。重启不换默认，不说后半句。
    said = f"{made}{kernel}：{state['description']}（{_status(state)}）。{then}"
    return _said(f"{said}\n\n{_opening(state, python)}", kernel)


def _said(text: str, kernel: str | None = None) -> ToolResult:
    """``use`` 交回的一段话；说的是一台 kernel 时，它的号另放在 ``_meta`` 里。"""

    return ToolResult(content=[TextContent(type="text", text=text)], meta=None if kernel is None else {KERNEL_META: kernel})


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


def _named(source: str, reader: header.Reader, kernel: str | None) -> str | None:
    """这一格点名交给哪一台：参数，或格子头的 ``--kernel``；都没写是 None。两处都写时是不是同一台，由 kernel 对象核对。"""

    try:
        said = header.read(source, reader)
    except header.HeaderError as wrong:
        # 读格子头是为了挑 kernel，还没交给观察者：门上拒的照样记一行这一类请求的结局。
        waiting.refused_at_door(reader, None, "header_syntax", "mcp")
        raise ToolError(str(wrong)) from None
    return said.kernel if kernel is None else kernel


async def _kernel(client: PythonClient, kernel: str) -> ObjectHandle[Any]:
    try:
        return await find_kernel(client, kernel)
    except NoKernelError as missing:
        raise _UnreachedError(str(missing), kernel=kernel, reason="missing") from None


def _status(state: dict[str, Any]) -> str:
    return state["status"] if state["error"] is None else f"{state['status']}：{state['error']}"
