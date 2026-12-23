"""Windows 的作业对象：守护者那一侧，留好的口。

接口与每一项的意思在 ``platforms/keeper.py`` 的 ``Enclosure`` 与 ``Boundary``，原文在 ``platforms/systemd_scope/keeper.py``。每一项的说明写
Windows 上要怎样（loommux#029 的实测），函数体说还没有译本。拉起 kernel 时第一处说还没有译本的地方是 ``enclose``。

见 :ref:`Windows：留好的口`。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from loommux.platforms.windows import UNTRANSLATED


class Job:
    """这一生的边界：一个作业对象（``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``），守护者持有它唯一的句柄；守护者消失时系统收掉整组。"""

    def muster(self) -> None:
        """不用点名：作业不随父子关系变。"""

    def ask(self, spared: Collection[int]) -> None:
        """Windows 没有 SIGTERM，发得到一个进程的是控制台的 ``CTRL_BREAK_EVENT``，只到同一个控制台里、自己成组的进程（没有实测）。"""

        raise NotImplementedError(UNTRANSLATED)

    def remaining(self, spared: Collection[int]) -> int:
        """作业里的进程清单读得到（``QueryInformationJobObject``）。"""

        raise NotImplementedError(UNTRANSLATED)

    def reap(self) -> None:
        """关掉作业的句柄，系统收掉作业里的全部进程（实测：启动器、真解释器与全部后代，含 ``DETACHED_PROCESS`` 与请求 breakaway 的）。"""

        raise NotImplementedError(UNTRANSLATED)

    def usage(self) -> tuple[int, int] | None:
        """作业的 CPU 记账与进程清单可读（``QueryInformationJobObject``），内存用 psutil 按清单汇总。"""

        raise NotImplementedError(UNTRANSLATED)


def enclose(argv: Sequence[str], label: str) -> list[str]:
    """kernel 要在真解释器起来之前进作业：venv 的 ``Scripts\\python.exe`` 是启动器，再派生真解释器，起完再装只装进启动器。

    实测可行的一条路：挂起拉起（``creationflags=CREATE_SUSPENDED``，jupyter_client 原样交给 ``Popen``），装进作业，再恢复。另一条：照
    systemd-run 的样子写一个先进作业、再派生 kernel 的小壳，与原文同形。

    拉起 kernel 时第一处说还没有译本的地方：它在 ``start_kernel`` 取 KernelSpec 时被调用，日志管道已由调用方收好，异常交给监督。
    """

    raise NotImplementedError(UNTRANSLATED)


def boundary_of(pid: int) -> Job:
    """作业在拉起时就装好了，就绪以后核对 kernel 在作业里（``IsProcessInJob``）。"""

    raise NotImplementedError(UNTRANSLATED)


def settled(pid: int) -> Job | None:
    """作业在拉起时就有了，没有要等的握手。"""

    raise NotImplementedError(UNTRANSLATED)


def unstarted_reason() -> str | None:
    """拉起时开边界的若是一个小壳（见 ``enclose``），它说的话从这里交出。"""

    raise NotImplementedError(UNTRANSLATED)
