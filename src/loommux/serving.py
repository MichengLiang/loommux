"""``loommux serve``：守护进程的入口。

它是宿主，不是信使：命令行走到 ``serve`` 才导入这里，这里导入守护者、门与服务器的全部（:ref:`命令行：每一样公共能力一条命令`）。
选项由这里的解析器声明，``serve --help`` 读的也是它。值都从配置目录来，``serve`` 的选项只说用哪个目录、要不要报地址：一项设置
只有一个入口，命令行也从同一个目录读守护者听在哪里（:ref:`配置：往上找最近的 .loommux/`）。

``serve`` 的 docstring 就是 ``serve --help`` 的说明，只写给起守护进程的人；为什么这样，写在这里。入口先绑好、开始听，
再报地址、交给服务器：号码从绑定起一直有主，报出来时已经连得上（:ref:`守护者是一个宿主持有的应用`）。地址上装的是
:func:`loommux.create_app` 的全部，MCP 门也在其中（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。

日志也由宿主配：这个进程里谁说的话（loommux 自己的事件、Hypermorph、Anycorn、jupyter_client）都进根上同一个终端出口，
写 stderr，因为 stdout 的第一行归 ``--announce``；配置给了日志目录时再加一个按天滚动的文件出口，JSON 一行一条。没有调用方的
崩溃由三个钩子与入口写成 ``crash``（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import inspect
import logging
import logging.handlers
import os
import signal
import socket
import sys
import threading
from collections.abc import Sequence
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import anyio
from hypermorph import Runtime
from hypermorph.http.server import RuntimeServer

from loommux.contract import config, logs
from loommux.contract.config import address, reachable
from loommux.door.app import create_app
from loommux.door.mcp.door import McpDoor
from loommux.keeper.application import daemon
from loommux.keeper.daemon_object import checked_policy
from loommux.keeper.housekeeping.selection import Filter, Group
from loommux.platforms.keeper import Enclosure, enclosure, enclosures, native

if TYPE_CHECKING:
    from sys import UnraisableHookArgs

_log = logging.getLogger(__name__)

# asyncio.Runner 关门时，把被取消的任务连带冒出的异常交给事件循环的异常处理器，用的是这句话（asyncio/runners.py）。
_RUNNER_SHUTDOWN = "unhandled exception during asyncio.run() shutdown"


def configure_logging(level: str, file: Path | None = None, keep_days: int = 30) -> None:
    """根上装一个终端出口，级别照 ``level``；给了 ``file`` 时再装一个文件出口；没有调用方的崩溃经线程与 unraisable 两个钩子写成 ``crash``。

    文件出口从 INFO 记起，过零点滚成 ``daemon.jsonl.YYYY-MM-DD``，留 ``keep_days`` 份；只有守护者一个进程写它，按时间滚动的
    处理器在多个写者下不安全的那一条碰不到。根取两个出口里低的那一级：终端调成 warning 时文件照样有 INFO，kernel 里的级别
    随根（拉起每一生时读根的有效级别）。
    文件出口的每一条带上 ``daemon``：这一次守护进程起来的时刻（就是此刻），复盘凭它分开几次守护者的号。
    """

    terminal = logging.StreamHandler(sys.stderr)
    terminal.setFormatter(logs.TerminalFormatter("守护者"))
    terminal.setLevel(level.upper())
    handlers: list[logging.Handler] = [terminal]
    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        written = logging.handlers.TimedRotatingFileHandler(file, when="midnight", backupCount=keep_days, encoding="utf-8")
        written.setFormatter(logs.JsonFormatter("守护者", daemon=datetime.now().astimezone().isoformat(timespec="milliseconds")))
        written.setLevel(logging.INFO)
        handlers.append(written)
    root = logging.getLogger()
    for handler in handlers:
        handler.addFilter(logs.Context())
        root.addHandler(handler)
    root.setLevel(min(handler.level for handler in handlers))
    # MCP 库每次调用说一行 INFO（Processing request of type …、Created new transport …、Terminating session …）：会话与每次调用
    # 已经在 mcp.session.*、*.request 里记了，复盘数的是它们；库的这几行一天能占日志的一半，压到 WARNING，它的警告与错误照收。
    logging.getLogger("mcp").setLevel(logging.WARNING)
    logging.getLogger("mcp.server.streamable_http").addFilter(_not_a_closed_sse_writer)
    threading.excepthook = _thread_crashed
    sys.unraisablehook = _unraisable


def _not_a_closed_sse_writer(record: logging.LogRecord) -> bool:
    """滤掉 mcp 1.30.0 正常关会话时打的那一条 ERROR，什么都没坏（https://github.com/modelcontextprotocol/python-sdk/issues/3833）。

    客户端发 DELETE，``terminate()`` 关掉 standalone SSE writer 还在读的那条流，它以 ``ClosedResourceError`` 报“Error in standalone
    SSE writer”。只认这一条（消息与异常类型都对上），同一个 logger 的别的错照收。上游 2026-12-11 以 NOT_PLANNED 关了它：mcp 2.x
    已经把会话收尾关掉的流当作正常结束，1.x 只收严重与安全修复，这条日志够不上。门换成 postcard、不再用 mcp 的服务端时，删掉它与登记它
    的那一行（loommux#033，Hypermorph#181）。
    """

    # 记的人写了 exc_info=False，记录上留的就是 False，不是 None。
    closed = record.exc_info and isinstance(record.exc_info[1], anyio.ClosedResourceError)
    return not (closed and record.getMessage() == "Error in standalone SSE writer")


def _thread_crashed(crashed: threading.ExceptHookArgs) -> None:
    # 照默认的钩子，线程以 SystemExit 结束不算崩溃。
    if crashed.exc_type is SystemExit:
        return
    thread = "?" if crashed.thread is None else crashed.thread.name
    logs.event(_log, "crash", where=f"线程 {thread}", error=crashed.exc_value)


def _unraisable(unraisable: UnraisableHookArgs) -> None:
    where = unraisable.err_msg or "Exception ignored in"
    logs.event(_log, "crash", where=f"{where}: {unraisable.object!r}", error=unraisable.exc_value)


def _loop_crashed(_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    # 没人取结果的任务、回调里抛的异常：事件循环只把它们交给这里。任务名里有号（每个 kernel 的看护任务以号命名）。
    # 强行打断时（收尾途中第三次 Ctrl+C），KeyboardInterrupt 从 asyncio 收尾的半路穿出来，asyncio.Runner 关门时取消剩下的任务，
    # 把它们连带冒出的异常以这句话交到这里，那时 KeyboardInterrupt 正在被处理（2026-12-03 实测）。那是人催出来的，入口记
    # daemon.forced；两个条件都对上才不记，别的 crash 照记（:ref:`守护者是一个宿主持有的应用`）。
    if isinstance(sys.exception(), KeyboardInterrupt) and context.get("message") == _RUNNER_SHUTDOWN:
        return
    task = context.get("task") or context.get("future")
    where = context.get("message", "事件循环")
    if task is not None and hasattr(task, "get_name"):
        where = f"{where}（任务 {task.get_name()}）"
    logs.event(_log, "crash", where=where, error=context.get("exception"))


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 8811,
    startup: Sequence[str] = (),
    recycle_when: dict[Group, Filter] | None = None,
    announce: bool = False,
    log_level: str = "info",
    log_file: Path | None = None,
    log_keep_days: int = 30,
    directory: Path | None = None,
    how: config.How = "none",
    boundary: str | None = None,
) -> int:
    """守护进程：按号拉起与收掉 IPython kernel；Ctrl+C 或 SIGTERM 时先收掉全部 kernel，再关网络。

    设置写在配置目录里：从工作目录往上找最近的 .loommux/，或 --config DIR 点名一个；没有时全取默认，听 127.0.0.1:8811。
    config.py 里是听在哪里、每一生以什么为界、自动回收的初值、日志的级别与去处，startup/ 里是每个 kernel 开机与重启时执行的文件；
    loommux init 建一个带注释的目录。配置写错了（不认识的名字、不对的值），守护进程不启动，原因写在 stderr，以 2 退出。
    选的那一种边界（没写时这个操作系统的第一种，Linux 上是 systemd 用户实例的 scope）在这台机器上开不起来，同样以 2 退出：stderr 上是
    开它的那个工具的原话与别的选择，没有 systemd 用户实例的 Linux 在 config.py 里写 boundary = "process_tree"。

    地址上装的是 loommux.create_app 的全部：根地址是页面，/inspector 是检查器，三条路由交回醒来那一页，/mcp/ 是 MCP 门。
    日志写在标准错误上，一行一件事：时间、级别、哪个进程、事件名、一句话、字段。同样的记录默认还以 JSON 一行写进
    .loommux/logs/daemon.jsonl，按天滚动（config.py 的 log_dir 改位置，设 None 关掉）；没有配置目录时只写标准错误。
    卡住时 kill -USR1 <pid>：把所有线程的栈打到标准错误，进程照常跑。

    退出码：0，照请求停下了（Ctrl+C 或 SIGTERM，不论来得多早；收尾途中再按一次是催它快走，不等 kernel 收完尾，也是 0）；1，起不来（端口绑不上，
    多半是同一个配置已经有一台在听；或解释器缺 loommux 要的东西，例如没有 os.pidfd_open 的旧构建；原因一句写在 stderr）或崩了；
    2，配置不成立（连同选的边界开不起来），没有启动；130，收尾途中第三次 Ctrl+C，强行打断，收尾没走完。
    """

    configure_logging(log_level, log_file, log_keep_days)
    # 事件循环卡住的守护进程跑不到 Ctrl+C 与 SIGTERM 的处理，查卡在哪里先要它的栈；怎样从外面要，由平台定。它不经 logging，
    # 所以只到终端，不进日志文件：它是给终端前排查的人的。
    native.dump_stacks_on_request()
    logs.event(_log, "daemon.config", directory=None if directory is None else str(directory), how=how, boundary=enclosure(boundary)[0])
    # WSL 里连一个还没人听的回环端口要挂约 127 秒，托管的一方因此只读报出的那一行，不去探端口。
    # IPv6 的地址（例如 ::1）要 AF_INET6：create_server 默认只认 IPv4。页面的 e2e 绑 ::1，因为 WSL 对没人听的 ::1 当场拒绝。
    try:
        listener = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
    except OSError as unbound:
        # 绑不上不是程序的错，是环境此刻的样子（最常见的是同一个配置已经有一台在听）：读的人要的是该怎么办，不是回溯。
        url = address(host, port)
        # create_server 把地址拼进了 strerror；地址这一行已经说了，原因只取系统的那句。
        reason = os.strerror(unbound.errno) if unbound.errno else str(unbound)
        logs.event(_log, "daemon.unbound", url=url, reason=reason)
        likely = "（多半是另一台守护进程在听）" if unbound.errno == errno.EADDRINUSE else ""
        print(f"听不了 {url}：{reason}{likely}", file=sys.stderr)
        return 1
    port = listener.getsockname()[1]
    # 地址报出以后，托管的一方随时可能要它停，而服务器要到开始服务时才接管 SIGINT 与 SIGTERM：这段时间里由入口接住两种信号，
    # 结局与运行时一样，照请求停下、以 0 退出（:ref:`守护者是一个宿主持有的应用`）。SIGTERM 借 SIGINT 的处理，同样抛
    # KeyboardInterrupt；服务器开始服务时换上自己的处理，收尾以后还原成默认，离开这里再还原成原来的。装配本身出的错由入口写成 crash。
    stopping = signal.signal(signal.SIGTERM, signal.default_int_handler)
    # 开始服务以前的 KeyboardInterrupt 是起步那一段的停下请求；之后只有 Hypermorph 的接收器退了（收尾途中第三次）才会有。
    began = False
    with listener:
        try:
            if announce:
                print(address(host, port), flush=True)
            runtime = Runtime()
            # 同一个 MCP 门交给两边：门上挂它，守护者进入它的会话管理。
            mcp = McpDoor()
            # 地址在绑定以后才确定（--port 0），所以在这里交给守护者：它拉起每一生时把它写进那一生的环境。
            application = partial(
                daemon, startup=list(startup), recycle_when=recycle_when, url=reachable(host, port), mcp=mcp, boundary=boundary
            )
            server = RuntimeServer(create_app(runtime, mcp=mcp), runtime, host=host, port=port, application=application)
            # Anycorn 默认自己装一个写 stderr 的处理器、又向根传播：根上配了出口以后，它的每一句打两遍。交给它一个现成的 logger，
            # 它就只向根传播，与别的话同一个格式。
            server.config.errorlog = logging.getLogger("anycorn.error")
            logs.event(_log, "daemon.listening", url=address(host, port), level=log_level)

            async def serving() -> None:
                nonlocal began
                began = True
                # 事件循环的异常处理器只能在循环起来以后设。
                asyncio.get_running_loop().set_exception_handler(_loop_crashed)
                await server.serve_signals([listener])

            # RuntimeServer.run() 在 trio 上运行；jupyter_client 的异步接口建在 asyncio 上（zmq.asyncio、asyncio.wait_for），
            # 守护者在 trio 里第一次停 kernel 就会失败。所以同一个带信号的入口放到 asyncio 上跑。
            anyio.run(serving, backend="asyncio")
        except KeyboardInterrupt:
            if not began:
                return 0
            # 收尾途中的第三次：Hypermorph 接住前两次（第二次催它快走），第三次落回默认处理，收尾没有走完。
            logs.event(_log, "daemon.forced")
            return 130
        except (Exception, BaseExceptionGroup) as error:  # noqa: BLE001 - 写成 crash，带回溯：不然它只是 Python 打在 stderr 上的回溯，进不了以后的文件出口
            logs.event(_log, "crash", where="守护进程", error=error)
            return 1
        finally:
            signal.signal(signal.SIGTERM, stopping)
    return 0


def parser() -> argparse.ArgumentParser:
    """``serve`` 的选项与帮助。"""

    options = argparse.ArgumentParser(
        prog="loommux serve", description=inspect.getdoc(serve), formatter_class=argparse.RawDescriptionHelpFormatter
    )
    options.add_argument("--config", metavar="DIR", help="用哪个配置目录（一个 .loommux/），不再往上找；相对路径按工作目录解析。")
    options.add_argument(
        "--announce", action=argparse.BooleanOptionalAction, default=False, help="开始听以后往标准输出报一行实际地址；默认不报。"
    )
    return options


def main(arguments: Sequence[str]) -> int:
    """解析 ``serve`` 的选项、读配置目录、核对这台机器容得下它并运行守护进程，交回退出码。

    用法错由 argparse 以 2 退出，配置不成立也以 2 退出；解释器缺原文要的东西以 1 退出：都在绑端口之前。核对的两样见
    :ref:`用哪一种边界：部署的人说，serve 核对`。
    """

    said = parser().parse_args(list(arguments))
    try:
        directory, how = config.locate(Path.cwd(), said.config)
        settings = config.load(directory)
        # 每条筛选的形状照页面存下的那一种校验（selection.Filter），没有时间的存不成策略：在绑端口之前说出来。
        recycle_when = checked_policy(settings.recycle_when)  # pyright: ignore[reportArgumentType] - 形状正是这里校验的
        boundary, chosen = _named_boundary(directory, settings.boundary)
    except ValueError as wrong:
        print(f"配置不成立，守护进程不启动：{wrong}", file=sys.stderr)
        return 2
    if (missing := native.unmet()) is not None:
        print(f"守护进程起不来：{missing}", file=sys.stderr)
        return 1
    if (refused := _unopenable(boundary, chosen, directory, said=settings.boundary is not None)) is not None:
        print(f"配置不成立，守护进程不启动：{refused}", file=sys.stderr)
        return 2
    return serve(
        host=settings.host,
        port=settings.port,
        startup=[str(path) for path in config.startup_files(directory)],
        recycle_when=recycle_when,
        announce=said.announce,
        log_level=settings.log_level,
        log_file=config.log_file(directory, settings),
        log_keep_days=settings.log_keep_days,
        directory=directory,
        how=how,
        boundary=boundary,
    )


def _named_boundary(directory: Path | None, name: str | None) -> tuple[str, Enclosure]:
    """配置里写的那一种边界；没写取这个操作系统的第一种。

    :raises ValueError: 这台机器上没有这一种：照配置不成立的说法，说出是哪个文件、哪一项。
    """

    try:
        return enclosure(name)
    except ValueError as wrong:
        where = "" if directory is None else f"{directory / 'config.py'}："
        raise ValueError(f"{where}boundary = {name!r} 不对，{wrong}") from None


def _unopenable(name: str, chosen: Enclosure, directory: Path | None, *, said: bool) -> str | None:
    """选的那一种边界在这台机器上开不起来时，说给起守护进程的人的话：选了哪一种、从哪里来、那个工具的原话，下一行是还能选的与改法。

    不替他换：这台机器是哪一种，他最清楚（:ref:`用哪一种边界：部署的人说，serve 核对`）。
    """

    if (reason := chosen.unstarted_reason()) is None:
        return None
    where = f"写在 {directory / 'config.py'}" if said and directory is not None else "没写 boundary，取默认"
    refused = f"边界 {name}（{where}）开不起来：{reason}"
    others = [other for other in enclosures if other != name]
    if not others:
        return refused
    home = f"在 {directory / 'config.py'} 里" if directory is not None else "loommux init 建一个 .loommux/，在它的 config.py 里"
    return f'{refused}\n这台机器上还能选 {"、".join(others)}：{home}写 boundary = "{others[0]}"'
