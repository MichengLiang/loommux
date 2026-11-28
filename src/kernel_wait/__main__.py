"""守护进程：``python -m kernel_wait``，或安装后的 ``kernel-wait`` 命令。

进程入口拥有服务器、信号与退出：Ctrl+C 或 SIGTERM 时，宿主先退出守护者（收掉全部 kernel），再收束 Runtime 与网络。
地址上装的是 :func:`kernel_wait.create_app` 的全部：根地址是页面，``/inspector`` 是检查器，两条路由交回醒来那一页。
``--port 0`` 由系统挑端口，``--announce`` 在开始听以后往标准输出报一行实际地址。
"""

from __future__ import annotations

import argparse
import socket
from functools import partial

import anyio
from hypermorph import Runtime
from hypermorph.http.server import RuntimeServer

from kernel_wait.application import daemon
from kernel_wait.http import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="kernel-wait", description="守护者：按名字拉起与收掉 IPython kernel。")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8811, help="端口；0 由系统挑一个空着的")
    parser.add_argument("--startup", action="append", default=[], metavar="FILE", help="开机文件，每个 kernel 开机与重启时执行；可以给多次")
    parser.add_argument(
        "--recycle-after",
        type=int,
        default=None,
        metavar="MINUTES",
        help="自动回收：最后操作超过这么多分钟、又不在跑的 kernel 收掉；不给时关",
    )
    parser.add_argument("--announce", action="store_true", help="开始听以后往标准输出报一行实际地址")
    options = parser.parse_args()
    if options.recycle_after is not None and options.recycle_after < 1:
        parser.error("--recycle-after 至少 1 分钟")
    # 先绑好、开始听，再报地址、交给服务器：号码从绑定起一直有主，报出来时已经连得上（docs/explanation/design.rst 的“守护者是一个
    # 宿主持有的应用”）。WSL 里连一个还没人听的回环端口要挂约 127 秒，托管的一方因此只读这一行，不去探端口。
    # IPv6 的地址（例如 ::1）要 AF_INET6：create_server 默认只认 IPv4。页面的 e2e 绑 ::1，因为 WSL 对没人听的 ::1 当场拒绝。
    ipv6 = ":" in options.host
    listener = socket.create_server((options.host, options.port), family=socket.AF_INET6 if ipv6 else socket.AF_INET)
    port = listener.getsockname()[1]
    if options.announce:
        print(f"http://{f'[{options.host}]' if ipv6 else options.host}:{port}", flush=True)
    runtime = Runtime()
    app = create_app(runtime)
    application = partial(daemon, startup=options.startup, recycle_after=options.recycle_after)
    server = RuntimeServer(app, runtime, host=options.host, port=port, application=application)
    # RuntimeServer.run() 在 trio 上运行；jupyter_client 的异步接口建在 asyncio 上（zmq.asyncio、asyncio.wait_for），
    # 守护者在 trio 里第一次停 kernel 就会失败。所以同一个带信号的入口放到 asyncio 上跑。
    anyio.run(server.serve_signals, [listener], backend="asyncio")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
