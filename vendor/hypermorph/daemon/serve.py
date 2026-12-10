"""当一座楼跑：认领 → 服务 → 应用进入以后写名片、报就绪 → 开始停止时先收回名片。

楼在开始停止的那一刻收回名片——应用调用 ``request_stop``，或收到 ``SIGTERM``、``SIGINT``——然后才收尾、退出应用、
收束 Runtime 与网络。正在关门的楼若还亮着名片，后来的客户端会连上它、只拿到一个说不清的连接错误；名片先收回，
后来的客户端就去拉起，拿到 ``taken``，等老楼走完以后自己拉起的那一座赢下认领。
"""

from __future__ import annotations

import logging
import os
import signal
import socket
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, ExitStack
from pathlib import Path

import anyio
from anyio.abc import TaskStatus
from starlette.types import ASGIApp

from hypermorph.http.application import create_app
from hypermorph.http.server import RuntimeServer
from hypermorph.runtime import Runtime

from .config import DaemonConfig
from .convention import Card, PublishedCard, application_path, claim, publish_card, validate_name

logger = logging.getLogger(__name__)


class _Card:
    """这一座楼的名片：应用进入以后写下，开始停止时收回；收回在写下之前发生，就不再写。"""

    def __init__(self, cards: ExitStack, directory: Path, card: Card) -> None:
        self._cards = cards
        self._directory = directory
        self._card = card
        self._published: PublishedCard | None = None
        self.withdrawn = False

    def publish(self) -> bool:
        if self.withdrawn:
            return False
        self._published = self._cards.enter_context(publish_card(self._directory, self._card))
        return True

    def withdraw(self) -> None:
        self.withdrawn = True
        if self._published is not None:
            self._published.withdraw()


class _OnReady(TaskStatus[None]):
    """``RuntimeServer.serve`` 报告就绪的那一刻：写名片，再告诉拉起者。"""

    def __init__(self, card: _Card, ready: Callable[[], None] | None) -> None:
        self._card = card
        self._ready = ready

    def started(self, value: None = None) -> None:
        if self._card.publish() and self._ready is not None:
            self._ready()


async def serve_daemon[T](
    name: str,
    application: Callable[..., AbstractAsyncContextManager[T]],
    *,
    config: DaemonConfig,
    app: Callable[[Runtime], ASGIApp] | None = None,
    ready: Callable[[], None] | None = None,
    signals: bool = False,
) -> None:
    """以名字 ``name`` 当一座楼跑 ``application``，直到它停下。

    按完整配置认领目录、绑定监听地址，由 :class:`~hypermorph.http.server.RuntimeServer` 持有应用、
    以 ``app`` 交出的装配服务，省略时是带检查器的 :func:`~hypermorph.http.application.create_app`；应用进入以后写下名片，
    再调用 ``ready``。应用调用 ``request_stop`` 时先收回名片，再请宿主停下；
    ``signals`` 为真时，第一次 ``SIGTERM``、``SIGINT`` 同样先收回名片再请求停止，第二次取消还在进行的收尾。
    ``python -m hypermorph.daemon`` 就是它加上拉起的那一半。

    :param app: 收宿主的 Runtime、交回 ASGI 应用的可调用对象，与 ``Workbench.serve(app=…)`` 同形：应用自己装配了页面与路由时用它，
        检查器由它自己挂。要能按导入路径导入（拉起的进程照名片上的路径导入它）。
    :param ready: 名片写下以后调用一次；应用在进入期间就请求停止时不调用。
    :param config: 完整启动快照，目录、监听与应用关键字不在底层重新发现。
    :param signals: 由它接收进程信号；进程入口之外（例如测试）留给调用方。
    :raises DaemonTakenError: 已有一座楼攥着这个名字。
    """

    validate_name(name)
    path = application_path(application)
    assembly = None if app is None else application_path(app)
    directory = config.directory
    keywords = config.application_kwargs
    with claim(directory), ExitStack() as cards:
        logger.info("daemon %s claimed by pid %d; serving %s", name, os.getpid(), path)
        listener = cards.enter_context(_listener(config))
        card = _Card(cards, directory, Card(name=name, url=_url(config.host, listener.getsockname()[1]), pid=os.getpid(), application=path, config=config, app=assembly))

        def hosted(runtime: Runtime, request_stop: Callable[[], None]) -> AbstractAsyncContextManager[T]:
            def leave() -> None:
                card.withdraw()
                request_stop()

            return application(runtime, leave, **keywords)

        runtime = Runtime()
        server = RuntimeServer(create_app(runtime, inspector=True) if app is None else app(runtime), runtime, application=hosted)
        async with anyio.create_task_group() as tasks:
            if signals:
                tasks.start_soon(_follow_signals, server, card)
            # serve 收束并关闭交给它的监听 socket。
            await server.serve([listener], task_status=_OnReady(card, ready))
            tasks.cancel_scope.cancel()


def _listener(config: DaemonConfig) -> socket.socket:
    family = socket.AF_INET6 if ":" in config.host else socket.AF_INET
    listener = socket.socket(family, socket.SOCK_STREAM)
    try:
        # 服务主动结束连接会留下 TIME_WAIT；正常退出后同一监听意图应当立即可用，不靠重试或换端口。
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        listener.bind((config.host, config.port))
        return listener
    except BaseException as error:
        listener.close()
        if isinstance(error, OSError):
            error.add_note(f"daemon listener requested {config.host}:{config.port}")
        raise


def _url(host: str, port: int) -> str:
    target = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"http://{'[' + target + ']' if ':' in target else target}:{port}"


async def _follow_signals[T](server: RuntimeServer[T], card: _Card) -> None:
    with anyio.open_signal_receiver(signal.SIGINT, signal.SIGTERM) as incoming:
        async for _ in incoming:
            card.withdraw()
            server.request_shutdown()


__all__ = ["serve_daemon"]
