"""让网络组件取得 socket 副本，同时保留启动失败的清理地址。

fd:// 把裸描述符交给 Anycorn，若网络入口在接管前失败，描述符仍然需要
关闭。Config 的 create_sockets 接点在组件真正建立监听时复制 socket；
本模块持有实际 socket 对象，结束时关闭这些对象，不根据可能已复用的
描述符整数猜测所有权。调用方仍持有并收束原始监听器。

没有交来监听器时（``RuntimeServer(port=…)``），绑定交给 Anycorn 自己的 ``create_sockets``，这里记下它建的 socket，结束时同样关掉：
网络入口在接管之前失败（例如 TLS 证书读不出）时，没有别人关它们。中途绑不上时它自己把已经建的全部关掉再抛出，这是 0.20.2 起才有的
（https://github.com/davidbrochart/anycorn/issues/94），所以依赖从那一版起；漏掉的一个会被异常的 traceback 握成引用环，由垃圾回收
碰巧在哪一帧收掉，资源守卫就在哪里报一次没关的 socket（Hypermorph#054）。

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
        # 交给网络组件的 socket：调用方监听器的副本，或 Anycorn 按 bind 建的。
        self._handed: list[socket.socket] = []

    def create_sockets(self) -> Sockets:
        if self.listeners is None:
            sockets = super().create_sockets()
            self._handed = [*sockets.secure_sockets, *sockets.insecure_sockets, *sockets.quic_sockets]
            for listener in self._handed:
                # Anycorn 让它们可继承，为的是起多个工作进程；这里只有一个进程，应用用 os.system 起的子进程却会带走端口。
                listener.set_inheritable(False)
            return sockets
        self._handed = [listener.dup() for listener in self.listeners]
        return Sockets(
            self._handed if self.ssl_enabled else [],
            [] if self.ssl_enabled else self._handed,
            [],
        )

    def close_sockets(self) -> None:
        """关掉交给网络组件的那些；调用方交来的监听器由调用方关。"""

        for listener in self._handed:
            listener.close()
