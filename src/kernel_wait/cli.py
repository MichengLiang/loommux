"""命令行 ``kernel-wait``：起守护进程，按对象的命令，交一格、看一眼、接着等并打出醒来那一页。

守护者的每一样公共能力都有一条命令（``docs/explanation/design.rst`` 的“命令行：每一样公共能力一条命令”）。读的人里有只有
Bash 的 Agent：每次调用是一个新进程，什么都留不住，所以每次带上地址与 kernel 的名字。来路两种：

* 对象的命令（``daemon``、``board``、``kernel NAME``）由 Hypermorph 的 ``TyperProjection`` 从描述投出，帮助不连服务；
* 观察者那一侧的 ``cell``、``look``、``wait`` 手写：连上、取句柄、调用同名的函数、把那一页写到 stdout。它们的帮助是同名
  函数的 docstring，选项是格子头的语法（``header.parse``），说明都不在这里另写一份。``serve`` 是宿主，也手写。
"""

from __future__ import annotations

import inspect
import os
import socket
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from functools import partial
from typing import Annotated, Any, NoReturn

import anyio
import httpx
import typer
from hypermorph import CommandUnavailableError, ObjectHandle, ObjectNotFoundError, PythonClient, Runtime, describe_type
from hypermorph.http.server import RuntimeServer
from hypermorph.typer import TyperProjection

import kernel_wait
from kernel_wait import header, waiting
from kernel_wait.application import BOARD_ID, DAEMON_ID, Daemon, daemon
from kernel_wait.board import Board
from kernel_wait.header import HeaderError, Reader
from kernel_wait.http import create_app
from kernel_wait.kernel import Kernel
from kernel_wait.kernels import NAME_VARIABLE, URL_VARIABLE
from kernel_wait.selection import Filter, Running

URL = "http://127.0.0.1:8811"
"""环境里没有 ``KERNEL_WAIT_URL`` 时 ``--url`` 的默认值：``serve`` 默认听的那个地址。在 kernel 里不退回它。"""


class NoAddressError(ConnectionError):
    """在一个 kernel 里，它的守护者没有交出地址，命令行上也没写 ``--url``：不去猜默认的地址。"""


app = typer.Typer(
    help=(inspect.getdoc(kernel_wait) or "").splitlines()[0],
    no_args_is_help=True,
    rich_markup_mode=None,
)


@app.callback()
def configure(
    ctx: typer.Context,
    # 在 kernel-wait 的 kernel 里起的命令行，环境里有守护者交给那一生的地址与名字：不带 --url 就连托管它的守护者，
    # 署这个 kernel 的名字（docs/explanation/design.rst 的“kernel 里的 Kernels”）。
    url: Annotated[
        str | None,
        typer.Option(
            "--url",
            envvar=URL_VARIABLE,
            show_default=URL,
            help="守护者的地址；在守护者没有交出地址的 kernel 里不退回默认值；serve 不读它。",
        ),
    ] = None,
    caller: Annotated[str | None, typer.Option("--caller", envvar=NAME_VARIABLE, help="连接的署名；serve 不读它。")] = None,
) -> None:
    """连一个守护者，按它的命令；或者起一个守护者。"""

    # 只记下输入：帮助与补全不连服务。环境里有名字没有地址，是“我在一个 kernel 里，它的守护者没有交出地址”：
    # 默认的 8811 上可能是另一个守护者，按下的命令会落在别人的 kernel 上（实测），所以不退回它，记成没有地址，
    # 连的那一刻再说（design.rst 的“命令行”）。url 为 None 就是命令行上没写、环境里也没有（Click 把空的环境变量当作
    # 没设）；退回默认值由这里说出来，不去问参数的来源：Typer 自带一份 Click，它的 ParameterSource 与 click 包里的不是同一个。
    if url is None and not os.environ.get(NAME_VARIABLE):
        url = URL
    ctx.obj = {"url": url, "caller": caller}


@asynccontextmanager
async def _connected(ctx: typer.Context) -> AsyncIterator[PythonClient]:
    settings = ctx.find_root().obj
    if settings["url"] is None:
        raise NoAddressError(
            f"这个 kernel（{os.environ.get(NAME_VARIABLE)}）的守护者没有交出地址，不去猜 {URL}：那里可能是另一个守护者，"
            "也可能没人听。写 --url，或托管时把门的地址交给守护者（partial(kernel_wait.daemon, url=door.address)）"
        )
    # 回环与局域网的地址不该绕进环境里的代理，所以连接池不读它（Hypermorph 管家的命令行也这样连）。
    async with (
        httpx.AsyncClient(trust_env=False) as http,
        PythonClient.remote(settings["url"], client=http, caller=settings["caller"]) as client,
    ):
        yield client


def _object(object_id: str) -> Callable[[typer.Context], AbstractAsyncContextManager[ObjectHandle[Any]]]:
    @asynccontextmanager
    async def opened(ctx: typer.Context) -> AsyncIterator[ObjectHandle[Any]]:
        async with _connected(ctx) as client:
            yield await client.get(object_id)

    return opened


@asynccontextmanager
async def _kernel_object(ctx: typer.Context) -> AsyncIterator[ObjectHandle[Any]]:
    async with _connected(ctx) as client:
        yield await client.get(ctx.obj["name"])


daemon_commands = TyperProjection(describe_type(Daemon), open_object=_object(DAEMON_ID))
board_commands = TyperProjection(describe_type(Board), open_object=_object(BOARD_ID))
kernel_commands = TyperProjection(describe_type(Kernel), open_object=_kernel_object)


@kernel_commands.app.callback()
def select_kernel(ctx: typer.Context, name: Annotated[str, typer.Argument(help="kernel 的名字，也就是它的对象身份。")]) -> None:
    ctx.obj = {"name": name}


app.add_typer(daemon_commands.app, name="daemon")
app.add_typer(board_commands.app, name="board")
app.add_typer(kernel_commands.app, name="kernel")


def address(host: str, port: int) -> str:
    """监听在 ``host:port`` 上的 HTTP 地址；IPv6 的地址加方括号。"""

    return f"http://{f'[{host}]' if ':' in host else host}:{port}"


def reachable(host: str, port: int) -> str:
    """kernel 连回这个守护进程的地址：通配地址换成对应的回环地址。

    通配地址听着本机的每一处，而 kernel 与守护者总在同一台电脑上，连回环就到（docs/explanation/design.rst 的
    “kernel 里的 Kernels”）。
    """

    return address({"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host), port)


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="监听的地址；IPv6 也可以，例如 ::1。")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="端口；0 由系统挑一个空着的。")] = 8811,
    startup: Annotated[list[str] | None, typer.Option(metavar="FILE", help="开机文件，每个 kernel 开机与重启时执行；可以给多次。")] = None,
    recycle_after: Annotated[
        int | None,
        typer.Option(min=1, metavar="MINUTES", help="自动回收：最后操作超过这么多分钟的 kernel 收掉；不给时关。"),
    ] = None,
    recycle_running: Annotated[
        Running | None,
        typer.Option(help="自动回收时在跑的怎样对待：exclude 不收（默认）、include 也收、only 只收在跑的；要与 --recycle-after 一起给。"),
    ] = None,
    announce: Annotated[bool, typer.Option(help="开始听以后往标准输出报一行实际地址。")] = False,
) -> None:
    """守护进程：按名字拉起与收掉 IPython kernel；Ctrl+C 或 SIGTERM 时先收掉全部 kernel，再关网络。

    地址上装的是 kernel_wait.create_app 的全部：根地址是页面，/inspector 是检查器，三条路由交回醒来那一页。
    """

    # 两个选项拼成同一个筛选（selection.Filter），与页面上“设为自动回收”存下的是同一种值；没有时间的筛选存不成策略。
    if recycle_running is not None and recycle_after is None:
        _fail("--recycle-running 要与 --recycle-after 一起给：自动回收的筛选要写最后操作超过多少分钟", 2)
    recycle_when = None if recycle_after is None else Filter(idle_minutes=recycle_after, running=recycle_running or "exclude")
    # 先绑好、开始听，再报地址、交给服务器：号码从绑定起一直有主，报出来时已经连得上（docs/explanation/design.rst 的“守护者是一个
    # 宿主持有的应用”）。WSL 里连一个还没人听的回环端口要挂约 127 秒，托管的一方因此只读这一行，不去探端口。
    # IPv6 的地址（例如 ::1）要 AF_INET6：create_server 默认只认 IPv4。页面的 e2e 绑 ::1，因为 WSL 对没人听的 ::1 当场拒绝。
    ipv6 = ":" in host
    listener = socket.create_server((host, port), family=socket.AF_INET6 if ipv6 else socket.AF_INET)
    port = listener.getsockname()[1]
    if announce:
        print(address(host, port), flush=True)
    runtime = Runtime()
    # 地址在绑定以后才确定（--port 0），所以在这里交给守护者：它拉起每一生时把它写进那一生的环境。
    application = partial(daemon, startup=startup or [], recycle_when=recycle_when, url=reachable(host, port))
    server = RuntimeServer(create_app(runtime), runtime, host=host, port=port, application=application)
    # RuntimeServer.run() 在 trio 上运行；jupyter_client 的异步接口建在 asyncio 上（zmq.asyncio、asyncio.wait_for），
    # 守护者在 trio 里第一次停 kernel 就会失败。所以同一个带信号的入口放到 asyncio 上跑。
    try:
        anyio.run(server.serve_signals, [listener], backend="asyncio")
    except KeyboardInterrupt:
        raise typer.Exit(130) from None


# 选项不由命令声明，原样交给格子头的解析器：一个语法一份（design.rst 的“命令行”，“说明与选项只维护一份”）。
_PASSTHROUGH = {"allow_extra_args": True, "ignore_unknown_options": True}

# 普通赋值而不是 type 语句：Typer 读参数注解时不展开 TypeAliasType。
Name = Annotated[str, typer.Argument(metavar="NAME", help="kernel 的名字；写在选项前面。")]
Source = Annotated[str | None, typer.Option("--source", metavar="TEXT", help="要交的代码；不给时从 stdin 读到底。")]


def _page_command(function: Callable[..., object], reader: Reader) -> Callable[[Callable[..., None]], Callable[..., None]]:
    """手写命令的装饰：帮助是同名函数的 docstring，后面接格子头里这个读者认得的选项与说明。"""

    doc = inspect.getdoc(function) or ""
    # Click 会把一段里的换行重排成一行，docstring 里一行一条的列表就挤在一起；每段前面一个 \b，照写下的样子显示。
    shown = "\n\n".join(f"\b\n{paragraph}" for paragraph in doc.split("\n\n"))
    # \b 让 Click 不重排紧跟着的那一段：选项一行一个，对齐照 options_help 排好的样子。
    epilog = "选项与源码第一行的 %%kernel_wait 是同一个语法：\n\n\b\n" + header.options_help(reader)
    return app.command(name=function.__name__, help=shown, short_help=doc.splitlines()[0], epilog=epilog, context_settings=_PASSTHROUGH)


def _fail(message: str, code: int) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(code)


def _said(ctx: typer.Context, name: str, reader: Reader) -> header.Header:
    # Click 把写在名字前面的选项当成名字：说出来，不去连一个叫 --wait 的 kernel。
    if name.startswith("-"):
        _fail(f"kernel 的名字写在选项前面，收到 {name!r}", 2)
    try:
        return header.parse(ctx.args, reader)
    except HeaderError as wrong:
        _fail(str(wrong), 2)


def _source(source: str | None) -> str:
    text = sys.stdin.read() if source is None else source
    if not text.strip():
        _fail("没有要交的代码：--source 给它，或从 stdin 送进来", 2)
    return text


def _print_page(ctx: typer.Context, name: str, wait: Callable[[ObjectHandle[Any]], Awaitable[waiting.Wakeup]]) -> None:
    """连上、取名字为 ``name`` 的 kernel、等它醒来，把那一页写到 stdout；拿不到那一页时原因写到 stderr。"""

    async def page() -> waiting.Wakeup:
        async with _connected(ctx) as client:
            try:
                handle = await client.get(name)
            except ObjectNotFoundError:
                handle = None
            # 守护者与看板也住在同一个目录里，它们没有格子可交。
            if handle is None or handle.descriptor.qualname != "Kernel":
                _fail(f"没有叫 {name} 的 kernel", 1)
            return await wait(handle)

    try:
        woke = anyio.run(page, backend="asyncio")
    except KeyboardInterrupt:
        # 不想等了只是观察者走开：格子照常跑，不碰 kernel（停下这一格是 kernel NAME interrupt）。
        raise typer.Exit(130) from None
    except CommandUnavailableError as refused:
        _fail(str(refused), 1)
    except ValueError as wrong:
        # 同名函数的用法错：格子头的语法、同一个说法两处都说了。
        _fail(str(wrong), 2)
    except NoAddressError as missing:
        _fail(str(missing), 1)
    except (httpx.HTTPError, OSError) as unreachable:
        _fail(f"连不上 {ctx.find_root().obj['url']}：{unreachable}", 1)
    # 拿到那一页就以 0 退出，不论醒来的原因：原因是那一页的第一行，格子里的错误是那一页的内容。
    typer.echo(repr(woke))


@_page_command(waiting.cell, "cell")
def cell(ctx: typer.Context, name: Name, source: Source = None) -> None:
    said = _said(ctx, name, "cell")
    text = _source(source)
    _print_page(
        ctx,
        name,
        lambda handle: waiting.cell(
            handle, text, full_output=said.full_output, watches=said.watches, timeout=said.wait, silence=said.silence
        ),
    )


@_page_command(waiting.look, "look")
def look(ctx: typer.Context, name: Name, source: Source = None) -> None:
    said = _said(ctx, name, "look")
    text = _source(source)
    _print_page(ctx, name, lambda handle: waiting.look(handle, text, full_output=said.full_output, timeout=said.wait, silence=said.silence))


@_page_command(waiting.wait, "wait")
def wait(ctx: typer.Context, name: Name) -> None:
    said = _said(ctx, name, "wait")
    timeout = waiting.DEFAULT_SECONDS if said.wait is None else said.wait
    silence = waiting.DEFAULT_SECONDS if said.silence is None else said.silence
    _print_page(ctx, name, lambda handle: waiting.wait(handle, watches=said.watches, timeout=timeout, silence=silence))


def main() -> None:
    """运行命令行。"""
    app()
