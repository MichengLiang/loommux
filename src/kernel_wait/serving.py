"""``kernel-wait serve``：守护进程的入口。

它是宿主，不是信使：命令行走到 ``serve`` 才导入这里，这里导入守护者、门与服务器的全部（:ref:`命令行：每一样公共能力一条命令`）。
选项由这里的解析器声明，``serve --help`` 读的也是它。

``serve`` 的 docstring 就是 ``serve --help`` 的说明，只写给起守护进程的人；为什么这样，写在这里。入口先绑好、开始听，
再报地址、交给服务器：号码从绑定起一直有主，报出来时已经连得上（:ref:`守护者是一个宿主持有的应用`）。地址上装的是
:func:`kernel_wait.create_app` 的全部，MCP 门也在其中（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
"""

from __future__ import annotations

import argparse
import inspect
import socket
from collections.abc import Sequence
from functools import partial
from typing import get_args

import anyio
from hypermorph import Runtime
from hypermorph.http.server import RuntimeServer

from kernel_wait.door.app import create_app
from kernel_wait.door.mcp.door import McpDoor
from kernel_wait.keeper.application import daemon
from kernel_wait.keeper.selection import Filter, Group, Running


def address(host: str, port: int) -> str:
    """监听在 ``host:port`` 上的 HTTP 地址；IPv6 的地址加方括号。"""

    return f"http://{f'[{host}]' if ':' in host else host}:{port}"


def reachable(host: str, port: int) -> str:
    """kernel 连回这个守护进程的地址：通配地址换成对应的回环地址。

    通配地址听着本机的每一处，而 kernel 与守护者总在同一台电脑上，连回环就到（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`）。
    """

    return address({"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host), port)


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 8811,
    startup: Sequence[str] = (),
    recycle_when: dict[Group, Filter] | None = None,
    announce: bool = False,
) -> int:
    """守护进程：按名字拉起与收掉 IPython kernel；Ctrl+C 或 SIGTERM 时先收掉全部 kernel，再关网络。

    地址上装的是 kernel_wait.create_app 的全部：根地址是页面，/inspector 是检查器，三条路由交回醒来那一页，/mcp/ 是 MCP 门。
    """

    # WSL 里连一个还没人听的回环端口要挂约 127 秒，托管的一方因此只读报出的那一行，不去探端口。
    # IPv6 的地址（例如 ::1）要 AF_INET6：create_server 默认只认 IPv4。页面的 e2e 绑 ::1，因为 WSL 对没人听的 ::1 当场拒绝。
    listener = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
    port = listener.getsockname()[1]
    if announce:
        print(address(host, port), flush=True)
    runtime = Runtime()
    # 同一个 MCP 门交给两边：门上挂它，守护者进入它的会话管理。
    mcp = McpDoor()
    # 地址在绑定以后才确定（--port 0），所以在这里交给守护者：它拉起每一生时把它写进那一生的环境。
    application = partial(daemon, startup=list(startup), recycle_when=recycle_when, url=reachable(host, port), mcp=mcp)
    server = RuntimeServer(create_app(runtime, mcp=mcp), runtime, host=host, port=port, application=application)
    # RuntimeServer.run() 在 trio 上运行；jupyter_client 的异步接口建在 asyncio 上（zmq.asyncio、asyncio.wait_for），
    # 守护者在 trio 里第一次停 kernel 就会失败。所以同一个带信号的入口放到 asyncio 上跑。
    try:
        anyio.run(server.serve_signals, [listener], backend="asyncio")
    except KeyboardInterrupt:
        return 130
    return 0


def _minutes(text: str) -> int:
    minutes = int(text)
    if minutes < 1:
        raise argparse.ArgumentTypeError(f"要至少 1 分钟，收到 {text!r}")
    return minutes


def parser() -> argparse.ArgumentParser:
    """``serve`` 的选项与帮助。"""

    options = argparse.ArgumentParser(
        prog="kernel-wait serve", description=inspect.getdoc(serve), formatter_class=argparse.RawDescriptionHelpFormatter
    )
    options.add_argument("--host", default="127.0.0.1", help="监听的地址；IPv6 也可以，例如 ::1。")
    options.add_argument("--port", type=int, default=8811, help="端口；0 由系统挑一个空着的。")
    options.add_argument(
        "--startup", action="append", default=[], metavar="FILE", help="开机文件，每个 kernel 开机与重启时执行；可以给多次。"
    )
    options.add_argument(
        "--recycle-after",
        type=_minutes,
        metavar="MINUTES",
        help="自动回收没人声明过在场的一组：最后操作超过这么多分钟的收掉；不给时这一组不自动收。",
    )
    options.add_argument(
        "--recycle-away",
        type=_minutes,
        metavar="MINUTES",
        help="自动回收有人声明过在场的一组：这一家没人按住、离开超过这么多分钟的收掉；不给时这一组不自动收。",
    )
    options.add_argument(
        "--recycle-running",
        choices=get_args(Running),
        help="自动回收时在跑的怎样对待：exclude 不收（默认）、include 也收、only 只收在跑的；两组都用，要与 --recycle-after 或 --recycle-away 一起给。",
    )
    options.add_argument("--announce", action=argparse.BooleanOptionalAction, default=False, help="开始听以后往标准输出报一行实际地址。")
    return options


def main(arguments: Sequence[str]) -> int:
    """解析 ``serve`` 的选项并运行守护进程，交回退出码；用法错由 argparse 以 2 退出。"""

    options = parser()
    said = options.parse_args(list(arguments))
    # 选项拼成每组一条筛选（selection.Filter），与页面上“设为自动回收”存下的是同一种值；没有时间的筛选存不成策略。
    if said.recycle_running is not None and said.recycle_after is None and said.recycle_away is None:
        options.error("--recycle-running 要与 --recycle-after 或 --recycle-away 一起给：自动回收的筛选要写时间")
    running = said.recycle_running or "exclude"
    recycle_when: dict[Group, Filter] = {}
    if said.recycle_after is not None:
        recycle_when["undeclared"] = Filter(idle_minutes=said.recycle_after, away_minutes=None, running=running)
    if said.recycle_away is not None:
        recycle_when["declared"] = Filter(idle_minutes=None, away_minutes=said.recycle_away, running=running)
    return serve(host=said.host, port=said.port, startup=said.startup, recycle_when=recycle_when, announce=said.announce)
