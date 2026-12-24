"""等一个活对象变成某个样子：kernel、看板、在场簿都是活对象，等法只有一种（:ref:`共用的夹具`）。

建在 SDK 的 ``hypermorph.wait`` 上，不经 ``loommux.wait``：守护者一侧的测试等自己的对象，不必先信观察者那一层；被测的正是
``loommux.wait`` 时，测试直接用它，自己看 ``reason``。时限只防挂住（:ref:`判据只取决于被测的树`）。
"""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import anyio
import anyio.lowlevel
import hypermorph
from hypermorph import ObjectHandle


async def becomes(handle: ObjectHandle[Any], until: Callable[[Mapping[str, Any]], bool], *, within: float = 30) -> dict[str, Any]:
    """等它的状态合 ``until``，交回那一刻的状态；到点或它先结束了，当场失败，附上最后看到的样子。"""

    woke = await hypermorph.wait(handle, until, timeout=within)
    seen = woke.snapshot.to_dict()
    assert woke.reason == "reached", f"{handle.descriptor.object_id} 没有变成要等的样子（{woke.reason}），最后看到 {seen}"
    return seen


async def ended(handle: ObjectHandle[Any], *, within: float = 30) -> None:
    """等它这一生结束，例如 kernel 收完。"""

    woke = await hypermorph.wait(handle, timeout=within)
    assert woke.reason == "ended", f"{handle.descriptor.object_id} 没有结束（{woke.reason}），最后看到 {woke.snapshot.to_dict()}"


async def kernels_become(
    book: ObjectHandle[Any], until: Callable[[Mapping[str, Any]], bool], *, within: float = 30
) -> dict[str, dict[str, Any]]:
    """看板与在场簿都按号记着每一台 kernel：等那张表（``kernels``）合 ``until``，交回它。"""

    return (await becomes(book, lambda state: until(state["kernels"]), within=within))["kernels"]


async def all_blocked() -> None:
    """等到这个事件循环里别的任务都停在等的地方。说的与 ``anyio.wait_all_tasks_blocked()`` 一样，也由它来判，只是不白等。

    asyncio 那一侧，它第一眼看到还有任务没停下，就固定睡 0.1 秒再看，而刚起的任务第一眼总是没停下：2026-12-25 单元层里有二十几条各付了一次以上，
    占去全部用时近两成。所以先让事件循环空转，转完再请它看。那时停下要 1～21 圈，给 100 圈，一两毫秒；不够时照旧睡，只是慢，结论一样。
    """

    for _ in range(100):
        await anyio.lowlevel.checkpoint()
    await anyio.wait_all_tasks_blocked()


async def waits_then[T](wait: Callable[[], Awaitable[T]], act: Callable[[], Awaitable[object]]) -> T:
    """先让等的一方等上，再做 ``act``，交回它醒来时拿到的：醒来就证明它是被 ``act`` 叫醒的。

    Runtime 与观察都在这个进程里：:func:`all_blocked` 返回时，等的一方已经看过此刻的状态、停在等的地方。
    原先让 ``act`` 先睡 0.3 秒，机器慢时它可能抢在观察之前，等的一方一来就看到结果，测试空过（docs/explanation/testing.rst
    的“判据只取决于被测的树”）。
    """

    woke: T | None = None

    async def run() -> None:
        nonlocal woke
        woke = await wait()

    with anyio.fail_after(5):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(run)
            await all_blocked()
            await act()
    assert woke is not None
    return woke
