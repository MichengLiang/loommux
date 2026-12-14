"""闸门：kernel 里的一格等测试打开的一扇门，“什么时候放它走”由测试决定，不靠它睡多久。

一格要比闹钟活得久、要在测试看它的时候还在跑，原先写成睡一个比闹钟长的时长：机器慢时，睡 2 秒的格子可能在 0.5 秒的闹钟
之前就开始等，也可能等到闹钟响时已经睡完（:ref:`共用的夹具`与 :ref:`判据只取决于被测的树`）。
门是 ``tmp_path`` 下的一个文件：kernel 与测试在同一台机器上，文件出现就是门开了。

门开之前，kernel 里每 10 毫秒看一眼文件：等中断的测试要事件循环安静，不用闸门（它们等 ``anyio.sleep_forever()``）。
"""

import textwrap
from collections.abc import Callable
from pathlib import Path

import anyio
import pytest


class Gate:
    """一扇门：``holds``、``awaits`` 与 ``job`` 是放进格子里的源码，``open()`` 放它走。

    也能反过来用：kernel 走到某处时写下 ``path``，测试 ``arrived()`` 等它。
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    @property
    def holds(self) -> str:
        """占着执行它的线程等门开，像 ``time.sleep``：前台这一格一直占着主线程。"""
        return f"import os as _os, time as _time\nwhile not _os.path.exists({str(self.path)!r}):\n    _time.sleep(0.01)\n"

    @property
    def awaits(self) -> str:
        """在事件循环上等门开，像 ``await anyio.sleep``：让出循环，监视与别的任务照跑。"""
        return f"import os as _os, anyio as _anyio\nwhile not _os.path.exists({str(self.path)!r}):\n    await _anyio.sleep(0.01)\n"

    @property
    def job(self) -> str:
        """一个等门开的协程函数 ``job``，给 ``watches.start('w', job())`` 用：这个监视什么时候结束由测试决定。"""
        return f"async def job():\n{textwrap.indent(self.awaits, '    ')}"

    def open(self) -> None:
        self.path.touch()

    async def arrived(self) -> None:
        """等 kernel 写下这个文件，再收走它，同一扇门可以再用一次。"""
        with anyio.fail_after(20):
            # kernel 里写下的文件是外部状态，没有可以等的事件，只能隔一会儿看一眼。
            while not self.path.exists():  # noqa: ASYNC110
                await anyio.sleep(0.01)
        self.path.unlink()


type GateFactory = Callable[..., Gate]


@pytest.fixture
def gate(tmp_path: Path) -> GateFactory:
    """造门的工厂：``gate("名字")``；一条测试里可以有几扇，名字区分它们。"""

    def make(name: str = "gate") -> Gate:
        return Gate(tmp_path / f"gate-{name}")

    return make
