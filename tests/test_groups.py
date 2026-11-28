"""一组 kernel（docs/explanation/design.rst 的“一组 kernel：名字就是组，回收带走子树”）：名字就是组，回收带走子树。

前几条起真实的守护者与 kernel；最后一条用替身核对连带回收的规则本身：它只看此刻目录里的（名字, 一生）。父 kernel 回收
开始以后才开出来的孩子、同名再开的新父 kernel，这两个时机在真实的守护者里很难恰好撞上，规则对它们是同一句话。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import kernel_wait
from kernel_wait.application import Daemon, NoParentError, SlashInNameError, _orphans

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _daemon() -> AsyncIterator[tuple[Runtime, Daemon, PythonClient]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        yield runtime, keeper, client


async def _ready(client: PythonClient, name: str) -> ObjectHandle[Any]:
    handle = await client.get(name)
    assert (await kernel_wait.wait(handle, kernel_wait.is_idle, timeout=30)).reason == "reached"
    return handle


async def _ends(handle: ObjectHandle[Any]) -> bool:
    return (await kernel_wait.wait(handle, lambda _state: False, timeout=30, silence=30)).reason == "ended"


async def test_the_name_is_the_group_and_recycling_takes_the_subtree(tmp_path: Path) -> None:
    async with _daemon() as (runtime, keeper, client):
        await runtime.submit(keeper.create, "a", str(tmp_path))
        a = await _ready(client, "a")
        await runtime.submit(keeper.create, "b", str(tmp_path), "a")
        b = await _ready(client, "a/b")
        await runtime.submit(keeper.create, "c", str(tmp_path), "a/b")
        c = await _ready(client, "a/b/c")
        await runtime.submit(keeper.create, "solo", str(tmp_path))
        solo = await _ready(client, "solo")

        # 重启与进程自己退出都不带走孩子：孩子属于父 kernel 这个对象，不属于它的某一次进程。
        await a.restart()
        await _ready(client, "a")
        await kernel_wait.cell(a, "import os; os._exit(3)")
        assert (await kernel_wait.wait(a, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
        assert (await b.snapshot())["status"] == "idle" and (await c.snapshot())["status"] == "idle"

        # 回收 a：整棵子树随之回收，顶层的 solo 不受影响。
        await a.recycle()
        assert await _ends(b) and await _ends(c)
        assert (await solo.snapshot())["status"] == "idle"


async def test_a_group_is_asked_for_by_its_parent_and_the_name_has_no_slash(tmp_path: Path) -> None:
    async with _daemon() as (runtime, keeper, client):
        with pytest.raises(SlashInNameError):
            await runtime.submit(keeper.create, "a/b", str(tmp_path))
        with pytest.raises(NoParentError, match="没有叫 nobody 的 kernel"):
            await runtime.submit(keeper.create, "b", str(tmp_path), "nobody")
        # 守护者与看板也在目录里，但它们不是 kernel，放不进它们的组。
        with pytest.raises(NoParentError, match="没有叫 board 的 kernel"):
            await runtime.submit(keeper.create, "b", str(tmp_path), "board")
        await runtime.submit(keeper.create, "a", str(tmp_path))
        a = await _ready(client, "a")
        await a.recycle()
        with pytest.raises(NoParentError, match="a 正在回收"):
            await runtime.submit(keeper.create, "b", str(tmp_path), "a")


def test_a_child_whose_parent_life_is_gone_is_an_orphan() -> None:
    old, new, child_life = object(), object(), object()
    kernels = {"a/b": SimpleNamespace(_parent=old)}
    objects = SimpleNamespace(get=lambda name, *, as_type, life: kernels[name])

    def orphans(present: set[tuple[str, object]]) -> list[str]:
        return [name for name, _life, _kernel in _orphans(objects, present)]  # pyright: ignore[reportArgumentType]

    # 父 kernel 已经离开目录（孩子晚了一步才开出来，也是这个样子）。
    assert orphans({("a/b", child_life)}) == ["a/b"]
    # 同名的新父 kernel 是另一生，不认记着旧一生的孩子。
    assert orphans({("a", new), ("a/b", child_life)}) == ["a/b"]
    # 父 kernel 那一生还在：不是孤儿；顶层的 kernel 从来不是。
    kernels["a/b"] = SimpleNamespace(_parent=new)
    assert orphans({("a", new), ("a/b", child_life), ("solo", object())}) == []
