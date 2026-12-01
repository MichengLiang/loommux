"""MCP 的工具表：只投管自己 kernel 的几样；``cell``、``look``、``wait`` 调观察者的同一组函数，交回同一页。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, cast

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from hypermorph import CommandUnavailableError, ObjectHandle, ObjectNotFoundError, PythonClient, Runtime
from mcp.types import ContentBlock, ImageContent, TextContent
from pydantic import Field

from kernel_wait.contract import header
from kernel_wait.contract.names import BOARD_ID, DAEMON_ID
from kernel_wait.door.lookup import NoKernelError, find_kernel
from kernel_wait.door.mcp.sessions import Default, Sessions
from kernel_wait.observer import waiting
from kernel_wait.observer.page import Wakeup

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
display 出来的图作为图片块，与字按先后交回；看哪一块、多大，在 kernel 里裁好、缩好再 display。
查状态、读旧输出都是看一眼：look 一段 Outputs[12].splitlines()[-40:]、一次反射、一行列表推导。

会话连着时，默认的那一台算有人在用。只看一眼别人的 kernel，写 --kernel，不设默认。"""


def server(sessions: Sessions, runtime: Runtime) -> FastMCP:
    """工具表：只投管自己 kernel 的几样。输入的形状跟着写的是什么：写 Python 的只收一段文字，说法在格子头里；不写代码的给
    结构化参数（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。"""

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
            return await _listing(sessions, runtime)
        if not create and (cwd is not None or parent is not None):
            raise ToolError("cwd 与 parent 只在申请时说：要新申请写 create=true")
        return await _use(sessions, runtime, name, create=create, cwd=cwd, parent=parent)

    @server.tool(meta=_PAGE_META)
    async def cell(
        source: Annotated[str, Field(min_length=1, description="整格源码；交给谁、等多久都写在第一行的格子头里")],
    ) -> list[ContentBlock]:
        """交一格，再等它结束，交回醒来那一页。

        第一行可以是格子头，说这一格的约定与等它的说法：

            %%kernel_wait [--kernel NAME] [--full-output] [--wait SECONDS] [--silence SECONDS] [--watch NAME]...

        不写 --kernel 时交给会话的默认。闹钟先响时这一格照常在跑，用 wait 接着等。kernel 正忙时拒收，原因写着正在执行哪一格。
        这一格 display 出来的图作为图片块，与字按先后交回；看哪一块、多大，在 kernel 里裁好、缩好再 display。
        """

        said = _header(source, "cell")
        return await _page(sessions, runtime, said.kernel, lambda handle: waiting.cell(handle, source))

    @server.tool(meta=_PAGE_META)
    async def look(
        source: Annotated[str, Field(min_length=1, description="要看的代码；第一行可以是格子头")],
    ) -> list[ContentBlock]:
        """看一眼：在 kernel 的子壳里执行一段，不进历史，前台正忙着照样能看；交回醒来那一页。

        查状态、读旧输出都用它，例如 Outputs[12].splitlines()[-40:]；旧格子里的一张图，把 Outputs.raw(12) 里的那一项作为最后一个
        表达式，它就作为图片块再交回一次。第一行可以是格子头（不认 --watch）：

            %%kernel_wait [--kernel NAME] [--full-output] [--wait SECONDS] [--silence SECONDS]
        """

        said = _header(source, "look")
        return await _page(sessions, runtime, said.kernel, lambda handle: waiting.look(handle, source))

    @server.tool(meta=_PAGE_META)
    async def wait(
        kernel: Annotated[str | None, Field(description=header.option_help("--kernel"))] = None,
        watches: Annotated[list[str], Field(description=header.option_help("--watch"))] = [],  # noqa: B006 - 工具参数的默认值，FastMCP 不改它
        # 名字随门上 wait 路由的请求体；它是观察者的闹钟，到点交回一页，不是取消（observer/waiting.py 同一个理由）。
        timeout: Annotated[float | None, Field(gt=0, description=header.option_help("--wait"))] = None,  # noqa: ASYNC109
        silence: Annotated[float | None, Field(gt=0, description=header.option_help("--silence"))] = None,
    ) -> list[ContentBlock]:
        """接着等：默认等主壳此刻的这一格结束，点名监视就等监视；交回醒来那一页。"""

        return await _page(
            sessions,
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

        return await _press(sessions, runtime, kernel, "interrupt", "中断了 {name} 正在执行的那一格")

    @server.tool
    async def restart(kernel: _Which = None) -> str:
        """重启 kernel：变量与监视随旧进程消失，开机文件重新执行；默认仍指着它。"""

        return await _press(sessions, runtime, kernel, "restart", "{name} 在重启")

    @server.tool
    async def recycle(kernel: _Which = None) -> str:
        """回收 kernel：收掉它与它的子 kernel。回收的是默认的那一台时，之后要先 use 一台别的。"""

        return await _press(sessions, runtime, kernel, "recycle", "{name} 在回收")

    return server


async def _target(sessions: Sessions, client: PythonClient, kernel: str | None) -> ObjectHandle[Any]:
    """这次调用交给哪一台：写了名字就是它，没写用会话的默认。"""

    if kernel is not None:
        return await _kernel(client, kernel)
    session = sessions.caller()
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


async def _page(
    sessions: Sessions, runtime: Runtime, kernel: str | None, wait: Callable[[ObjectHandle[Any]], Awaitable[Wakeup]]
) -> list[ContentBlock]:
    """交给那一台、等它醒来，交回按块的那一页（:ref:`取：各扇门各取所需`）；拒绝交回门交回的那句原因。

    字是文字块，图是图片块，bundle 里的 base64 原样、MIME 类型照抄，不缩不压。没有图时只有一个文字块，与路由交回的那一页逐字
    相同。注解写内容块的列表，FastMCP 就不另生成一份 ``structuredContent``：图的 base64 不交两遍。
    """

    async with PythonClient.local(runtime) as client:
        handle = await _target(sessions, client, kernel)
        try:
            woke = await wait(handle)
        except (CommandUnavailableError, ValueError) as refused:
            raise ToolError(str(refused)) from None
    return [
        TextContent(type="text", text=block) if isinstance(block, str) else ImageContent(type="image", data=block.data, mimeType=block.mime)
        for block in woke.blocks()
    ]


async def _press(sessions: Sessions, runtime: Runtime, kernel: str | None, command: str, done: str) -> str:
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


async def _listing(sessions: Sessions, runtime: Runtime) -> str:
    """此刻的默认，与守护者有哪些 kernel：名字、状态、工作目录、最后操作。"""

    session = sessions.caller()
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
