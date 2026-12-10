"""让网络组件取得 socket 副本，同时保留启动失败的清理地址。

fd:// 把裸描述符交给 Anycorn，若网络入口在接管前失败，描述符仍然需要
关闭。Config 的 create_sockets 接点在组件真正建立监听时复制 socket；
本模块持有实际 socket 对象，结束时关闭这些对象，不根据可能已复用的
描述符整数猜测所有权。调用方仍持有并收束原始监听器。

没有交来监听器时（``RuntimeServer(port=…)``），端口也由这里绑定，再走同一条路：复制给 Anycorn，结束时关掉副本与
原件。不交给 Anycorn 的 ``create_sockets`` 去绑：它（与它分叉自的 Hypercorn 一样）先建 socket、再 bind，bind 抛出时不关
刚建的那个；那个 socket 被异常的 traceback 握着，成了一个引用环，只能等循环垃圾回收收掉，回收碰巧落在哪一帧，资源守卫
就在哪里报一次没关的 socket（Hypermorph#054；已报上游 https://github.com/davidbrochart/anycorn/issues/94 与
https://github.com/pgjones/hypercorn/issues/392）。半建好的 socket 在它的函数里，外面够不着，所以绑定不交给它。
Anycorn 的修复是 https://github.com/davidbrochart/anycorn/pull/96（已合进 main），0.20.1 不含；含它的版本发布、升级以后，
绑定交回 Anycorn 的 ``create_sockets``，``_bind`` 删掉。交来监听器时的复制与收束是所有权的事（描述符归调用方），与
#94 无关，升级时留着。

宿主的就绪不在这里：Anycorn 在 lifespan 启动、调用这个接点并把监听 socket listen 好以后，才经 ``task_status`` 报告
（:meth:`hypermorph.http.server.RuntimeServer.serve`）。
"""

from __future__ import annotations

import socket

from anycorn.config import Config, Sockets


class ListenerConfig(Config):
    """按 Anycorn 的配置接点交付监听器，并覆盖接管前后的清理。"""

    def __init__(self) -> None:
        super().__init__()
        # 空闲连接留得比客户端久：发请求的一方先放下空闲连接，服务端就不会在请求途中关它（RFC 9112 §9.5）。HTTPX 默认
        # 空闲 5 秒放下，Anycorn 默认也是 5 秒，两边相等时到期那一刻写上来的请求会读断，命令成了结果未知
        # （docs/explanation/runtime-lifecycle.rst“命令不自动重试”之后的几段）。
        self.keep_alive_timeout = 30.0
        self.listeners: list[socket.socket] | None = None
        # 端口由这里绑定时的原件，与交给 Anycorn 的副本一样由这里关。
        self._bound: list[socket.socket] = []
        self._copies: list[socket.socket] = []

    def create_sockets(self) -> Sockets:
        if self.listeners is None:
            self._bound = _bind(self.bind)
        for listener in self._bound if self.listeners is None else self.listeners:
            self._copies.append(listener.dup())
        return Sockets(
            self._copies if self.ssl_enabled else [],
            [] if self.ssl_enabled else self._copies,
            [],
        )

    def close_sockets(self) -> None:
        """关掉交给 Anycorn 的副本与这里绑定的原件；调用方交来的监听器由调用方关。"""

        for listener in (*self._copies, *self._bound):
            listener.close()


def _bind(binds: list[str]) -> list[socket.socket]:
    """按 ``host:port`` 绑定流式监听 socket；任何一个绑不上，已经建的全部关掉再抛出。

    ``socket.create_server`` 在 bind 失败时关掉它刚建的 socket，并照 Anycorn 一样设 ``SO_REUSEADDR``。不设 ``TCP_NODELAY``：
    Anycorn 用 AnyIO 的 TCP 监听器接受连接，它在 ``accept`` 时给每条连接设这个选项（两种后端都是），小响应不会被 Nagle
    与延迟 ACK 叠成约 40 ms。``RuntimeServer`` 只写 ``host:port`` 形式的 bind，Anycorn 认的 ``unix:``、``fd://`` 用不着。
    """

    bound: list[socket.socket] = []
    try:
        for bind in binds:
            host, _, port = bind.replace("[", "").replace("]", "").rpartition(":")
            listener = socket.create_server((host, int(port)), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
            bound.append(listener)
    except BaseException:
        for listener in bound:
            listener.close()
        raise
    return bound
