"""扮演别的机器：在这台 WSL 上复现部署 loommux 的人会遇到的环境，不用另找一台。"""

import os
from pathlib import Path


def without_systemd_user_instance(runtime: Path) -> dict[str, str]:
    """没有 systemd 用户实例的 Linux（多数容器与云沙箱）的环境：``systemd-run --user`` 找不到总线，当场失败。

    ``XDG_RUNTIME_DIR`` 指到 ``runtime``（一个空目录），去掉 ``DBUS_SESSION_BUS_ADDRESS``：原话是
    ``Failed to connect to bus: No such file or directory``，与豆包 2026-12 部署过的那台云沙箱一样（:ref:`进程树在 Linux 上`）。
    """

    runtime.mkdir(parents=True, exist_ok=True)
    return {**{name: value for name, value in os.environ.items() if name != "DBUS_SESSION_BUS_ADDRESS"}, "XDG_RUNTIME_DIR": str(runtime)}
