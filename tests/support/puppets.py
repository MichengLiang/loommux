"""没有进程的 kernel 对象，由测试推着走：在本地 Runtime 里打开，没有监督。

命令照常从句柄按；监督的结论（就绪、没能启动、进程退出）与读者交来的事件，由测试说出。测试经 :class:`Puppet` 的方法说，不直接按
:class:`~loommux.keeper.kernel_object.kernel.Kernel` 的私有入口：入口的参数变了，只改这里（:ref:`共用的夹具`）。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypermorph import CommandUnavailableError, ObjectGroup, ObjectHandle, PythonClient, Runtime

from loommux.contract.events import CellFinished, CellRunning, Event
from loommux.keeper.kernel_object.kernel import Kernel

# 监督在就绪时交来这一生的历史库；不翻历史的测试，一个不存在的路径就够。
NOWHERE = Path("/nonexistent/history.sqlite")


async def state(handle: ObjectHandle[Any]) -> dict[str, Any]:
    """它此刻的状态，字典。"""

    return (await handle.snapshot()).to_dict()


async def refused(command: Any, *args: Any) -> str:
    """按一条此刻按不得的命令，交回守卫说的原话。"""

    with pytest.raises(CommandUnavailableError) as raised:
        await command(*args)
    return str(raised.value)


@dataclass(frozen=True)
class Puppet:
    """一个 kernel 对象与它的句柄。``launch`` 是第几次拉起：说旧一生的事时才要给。"""

    runtime: Runtime
    kernel: Kernel
    handle: ObjectHandle[Any]

    async def ready(self, launch: int = 1, pid: int = 4242, history: Path = NOWHERE) -> None:
        """进程起来了。"""

        await self.runtime.submit(self.kernel._ready, launch, pid, history, ("3.13", "9.0"), None)

    async def hears(self, *events: Event, launch: int = 1) -> None:
        """读者交来这些事件，逐个落到状态上，每一个是一次提交。"""

        for event in events:
            await self.runtime.submit(self.kernel._accept, launch, event)

    async def runs(self, source: str, number: int) -> str:
        """交一格，带着格子号 ``number`` 执行完了，没有出错；交回票号。"""

        ticket = str(await self.handle.submit(source))
        await self.hears(CellRunning(ticket, number), CellFinished(ticket, "ok", None))
        return ticket

    async def wakes(self) -> None:
        """电脑刚睡醒，守护者对过钟了（睡了多久在交给它的 ``sleeps`` 上）。"""

        await self.runtime.submit(self.kernel._woke)

    async def died(self, reason: str, launch: int = 1) -> None:
        """进程自己退出了。"""

        await self.runtime.submit(self.kernel._died, launch, reason)

    async def failed(self, reason: str, launch: int = 1) -> None:
        """进程没能启动。"""

        await self.runtime.submit(self.kernel._failed, launch, reason)


async def place(runtime: Runtime, objects: ObjectGroup, client: PythonClient, identity: str, **given: Any) -> Puppet:
    """在已有的 Runtime 里打开一个，还没就绪；``given`` 原样交给 ``Kernel``。"""

    kernel = objects.open(identity, Kernel(**{"identity": identity, "cwd": "/work", "description": "测试", **given}))
    return Puppet(runtime, kernel, await client.get(identity))


@asynccontextmanager
async def puppet_kernel(
    identity: str = "1", *, ready: bool = True, pid: int = 4242, history: Path = NOWHERE, **given: Any
) -> AsyncIterator[Puppet]:
    """自带一个 Runtime 的一台；``ready`` 为假时停在启动中。"""

    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        puppet = await place(runtime, objects, client, identity, **given)
        if ready:
            await puppet.ready(pid=pid, history=history)
        yield puppet
