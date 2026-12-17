"""扮演别的机器：在这台 WSL 上复现部署 loommux 的人会遇到的环境，不用另找一台。"""

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def without_systemd_user_instance() -> Iterator[dict[str, str]]:
    """没有 systemd 用户实例的 Linux（多数容器与云沙箱）的环境：``systemd-run --user`` 找不到总线，当场失败。

    ``XDG_RUNTIME_DIR`` 指到一个空目录，去掉 ``DBUS_SESSION_BUS_ADDRESS``：原话是 ``Failed to connect to bus: No such file or directory``，与
    豆包 2026-12 部署过的那台云沙箱一样（:ref:`进程树在 Linux 上`）。目录建在 ``/tmp`` 下、不放进 ``tmp_path``：systemd-run 在它下面找总线的
    套接字，路径超过 Unix 套接字的 108 字节时，原话变成 ``Argument list too long``（2026-12-17 在一份放在项目 ``tmp/`` 下的副本里撞上）。
    """

    with tempfile.TemporaryDirectory(prefix="loommux-nobus-") as runtime:
        yield {**{name: value for name, value in os.environ.items() if name != "DBUS_SESSION_BUS_ADDRESS"}, "XDG_RUNTIME_DIR": runtime}
