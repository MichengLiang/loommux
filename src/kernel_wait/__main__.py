"""守护进程：``python -m kernel_wait``，或安装后的 ``kernel-wait`` 命令。

进程入口拥有服务器、信号与退出：Ctrl+C 或 SIGTERM 时，宿主先退出守护者（收掉全部 kernel），再收束 Runtime 与网络。
同一个地址的 ``/`` 是检查器网页。
"""

from __future__ import annotations

import argparse
from functools import partial

import anyio
from hypermorph import Runtime
from hypermorph.http.application import create_app
from hypermorph.http.server import RuntimeServer

from kernel_wait.application import daemon


def main() -> None:
    parser = argparse.ArgumentParser(prog="kernel-wait", description="守护者：按名字拉起与收掉 IPython kernel。")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8811)
    parser.add_argument(
        "--startup", action="append", default=[], metavar="FILE", help="开机文件，每个 kernel 开机与重启时执行；可以给多次"
    )
    options = parser.parse_args()
    runtime = Runtime()
    app = create_app(runtime, inspector=True)
    server = RuntimeServer(
        app, runtime, host=options.host, port=options.port, application=partial(daemon, startup=options.startup)
    )
    # RuntimeServer.run() 在 trio 上运行；jupyter_client 的异步接口建在 asyncio 上（zmq.asyncio、asyncio.wait_for），
    # 守护者在 trio 里第一次停 kernel 就会失败。所以同一个带信号的入口放到 asyncio 上跑。
    anyio.run(server.serve_signals, backend="asyncio")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
