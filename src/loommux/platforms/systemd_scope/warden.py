"""systemd 的 scope 的守夜人：守护者不在了，这一生自己收掉。

kernel 开机时，``platforms/systemd_scope/in_kernel.py`` 的 ``guard_life`` 在这一生的 scope 里以 ``python -I -S`` 按路径运行这个文件，参数是
守护者的 pidfd、这一生的 cgroup 与这一生的目录。site-packages 不在路径上，所以这里只用标准库、不导入 loommux；也只导入等待时要用
的几样：守夜人每一生一个，算在看板那一行的内存里。守护者一退出（pidfd 变得可读），删掉这一生的目录，对 cgroup 写 ``cgroup.kill``
（:ref:`守护者不在了，这一生自己收掉`）。
"""

from __future__ import annotations

import contextlib
import os
import select
import sys
from typing import NoReturn


def reap(life: str, home: str) -> NoReturn:
    """收掉这一生：删掉它的目录，守护者的临时目录里没有别的一生了也删掉，再写 ``cgroup.kill``。调用它的进程也在这一生里。"""

    import shutil

    # 先删目录：写下 cgroup.kill，自己也随之收到 SIGKILL。
    shutil.rmtree(home, ignore_errors=True)
    # 外层是守护者的临时目录：别的一生都走了，只剩守护者给 kernel 留的代码（keeper/life/code.py 的 PLACE）时，连它一起删。守护者已经不在，不会再有
    # 新的一生；每个守夜人都在删完自己的以后看一次，最后看的那一个删得掉。
    keeper = os.path.dirname(home)
    with contextlib.suppress(OSError):
        if set(os.listdir(keeper)) <= {"code"}:
            shutil.rmtree(keeper, ignore_errors=True)
    with open(os.path.join(life, "cgroup.kill"), "w") as kill:
        kill.write("1")
    os._exit(1)


def _watch(watched: int, life: str, home: str) -> NoReturn:
    """等守护者退出（pidfd 变得可读），然后收掉这一生。"""

    select.select([watched], [], [])
    reap(life, home)


if __name__ == "__main__":
    _watch(int(sys.argv[1]), sys.argv[2], sys.argv[3])
