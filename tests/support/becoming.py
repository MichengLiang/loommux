"""等一个活对象变成某个样子：kernel、看板、在场簿都是活对象，等法只有一种（:ref:`共用的夹具`）。

建在 SDK 的 ``hypermorph.wait`` 上，不经 ``loommux.wait``：守护者一侧的测试等自己的对象，不必先信观察者那一层；被测的正是
``loommux.wait`` 时，测试直接用它，自己看 ``reason``。时限只防挂住（:ref:`判据只取决于被测的树`）。
"""

from collections.abc import Callable, Mapping
from typing import Any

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
