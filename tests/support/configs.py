"""起守护进程用的临时配置目录（:doc:`/explanation/config`）。

``serve`` 的值只从配置目录来，测试要的端口 0、开机文件都写进一个临时的 ``.loommux/`` 再 ``--config`` 点名：在项目里往上找，
找到的是 kernel-wait 自己那一份（开发用，听 8812），开发时常开着它。
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path


def config_dir(root: Path, *, startup: Sequence[Path] = (), **settings: object) -> Path:
    """在 ``root`` 下写一个 ``.loommux/``，交回它：``config.py`` 写给的设置，端口默认 0、日志默认不落盘；``startup/`` 里是
    ``startup`` 的拷贝，按给的顺序编号（开机文件按名字的顺序执行）。"""

    home = root / ".loommux"
    (home / "startup").mkdir(parents=True)
    values = {"port": 0, "log_dir": None, **settings}
    (home / "config.py").write_text("".join(f"{name} = {value!r}\n" for name, value in values.items()), encoding="utf-8")
    for index, file in enumerate(startup):
        shutil.copyfile(file, home / "startup" / f"{index:02d}-{file.name}")
    return home
