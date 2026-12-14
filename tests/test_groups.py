"""一组 kernel（:ref:`一组 kernel：号就是组，回收带走子树`）：号就是组，回收带走子树；号按申请的先后发，只用一次。

前几条起真实的守护者与 kernel；最后一条用替身核对连带回收的规则本身：它只看此刻目录里有没有父 kernel 的号。父 kernel 回收
开始以后才开出来的孩子，这个时机在真实的守护者里很难恰好撞上，规则对它是同一句话。

证明的规格：:ref:`一组 kernel <对象 daemon::一组 kernel>`、:ref:`对象 daemon`。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import loommux
from loommux.contract import names
from loommux.contract.refusals import NoDirectoryError, NoParentError
from loommux.keeper.daemon_object import Daemon
from loommux.keeper.supervision import _orphans


@asynccontextmanager
async def _daemon(daemon: Any) -> AsyncIterator[tuple[Runtime, Daemon, PythonClient]]:
    async with daemon() as hosted:
        yield hosted.runtime, hosted.keeper, hosted.client


async def _ready(client: PythonClient, identity: str) -> ObjectHandle[Any]:
    handle = await client.get(identity)
    assert (await loommux.wait(handle, loommux.is_idle, timeout=30)).reason == "reached"
    return handle


async def _ends(handle: ObjectHandle[Any]) -> bool:
    return (await loommux.wait(handle, lambda _state: False, timeout=30, silence=30)).reason == "ended"


def test_a_number_is_its_parents_number_and_its_own_place_under_it() -> None:
    assert [names.child_of(None, 7), names.child_of("7", 2), names.child_of("7/2", 1)] == ["7", "7/2", "7/2/1"]
    assert [names.parent_of(kernel) for kernel in ("7", "7/2", "7/2/1")] == [None, "7", "7/2"]


async def test_numbers_go_by_asking_order_are_never_reused_and_children_count_under_their_parent(tmp_path: Path, daemon) -> None:
    async with _daemon(daemon) as (runtime, keeper, client):

        async def apply(description: str, parent: str | None = None) -> str:
            return (await runtime.submit(keeper.create, description, str(tmp_path), parent)).value

        assert await apply("主") == "1"
        assert await apply("跑测试", "1") == "1/1"
        # 描述可以相同：它不参与寻址。
        assert await apply("跑测试", "1") == "1/2"
        assert await apply("孙", "1/2") == "1/2/1"
        assert (await (await client.get("1/2")).snapshot())["description"] == "跑测试"

        one = await _ready(client, "1")
        await one.recycle()
        assert await _ends(one)
        # 回收了的号不再发。
        with pytest.raises(NoParentError):
            await apply("迟到的孩子", "1")
        assert await apply("又一台") == "2"

        # 被拒的申请不占号：拿还没发出的 3 做父亲被拒，3 发出以后它的第一个孩子仍是 3/1。
        with pytest.raises(NoParentError):
            await apply("早到的孩子", "3")
        assert await apply("第三台") == "3"
        assert await apply("孩子", "3") == "3/1"


def test_a_number_issued_in_a_transaction_that_did_not_commit_is_not_issued_again(tmp_path: Path) -> None:
    # 计数在事务外：打开对象失败、事务没有提交时，发出的号不收回，下一台照样往后数（号唯一、递增，不保证连续）。
    opened: list[str] = []

    def open_kernel(identity: str, _cwd: str, _description: str) -> None:
        opened.append(identity)
        if len(opened) == 1:
            raise RuntimeError("事务没有提交")

    keeper = Daemon(python="", startup=[], open_kernel=open_kernel, check_parent=lambda _parent: None)
    with pytest.raises(RuntimeError):
        keeper.create("a", str(tmp_path))
    assert keeper.create("b", str(tmp_path)) == "2"
    assert opened == ["1", "2"]


async def test_the_number_is_the_group_and_recycling_takes_the_subtree(tmp_path: Path, daemon) -> None:
    async with _daemon(daemon) as (runtime, keeper, client):
        await runtime.submit(keeper.create, "a", str(tmp_path))
        a = await _ready(client, "1")
        await runtime.submit(keeper.create, "b", str(tmp_path), "1")
        b = await _ready(client, "1/1")
        await runtime.submit(keeper.create, "c", str(tmp_path), "1/1")
        c = await _ready(client, "1/1/1")
        await runtime.submit(keeper.create, "solo", str(tmp_path))
        solo = await _ready(client, "2")

        # 重启与进程自己退出都不带走孩子：孩子属于父 kernel 这个对象，不属于它的某一次进程。
        await a.restart()
        await _ready(client, "1")
        await loommux.cell(a, "import os; os._exit(3)")
        assert (await loommux.wait(a, lambda state: state["status"] == "dead", timeout=30)).reason == "reached"
        assert (await b.snapshot())["status"] == "idle" and (await c.snapshot())["status"] == "idle"

        # 回收 1：整棵子树随之回收，顶层的 2 不受影响。
        await a.recycle()
        assert await _ends(b) and await _ends(c)
        assert (await solo.snapshot())["status"] == "idle"


async def test_a_group_must_be_an_open_kernel(tmp_path: Path, daemon) -> None:
    async with _daemon(daemon) as (runtime, keeper, client):
        with pytest.raises(NoParentError, match="没有号为 9 的 kernel"):
            await runtime.submit(keeper.create, "b", str(tmp_path), "9")
        # 写的不是号，三扇门的申请都在这里当场说出号怎样写；守护者与看板也在目录里，但它们的身份不是号，放不进它们的组。
        for wrong in ("build", "board"):
            with pytest.raises(NoParentError, match=f"'{wrong}' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2"):
                await runtime.submit(keeper.create, "b", str(tmp_path), wrong)
        await runtime.submit(keeper.create, "a", str(tmp_path))
        a = await _ready(client, "1")
        await a.recycle()
        with pytest.raises(NoParentError, match="1 正在回收"):
            await runtime.submit(keeper.create, "b", str(tmp_path), "1")


def test_a_child_whose_parent_number_is_gone_is_an_orphan() -> None:
    objects = SimpleNamespace(get=lambda name, *, as_type, life: SimpleNamespace(name=name))

    def orphans(present: set[tuple[str, object]]) -> list[str]:
        return sorted(name for name, _life, _kernel in _orphans(objects, present))  # pyright: ignore[reportArgumentType]

    # 父 kernel 已经离开目录（孩子晚了一步才开出来，也是这个样子）；孙辈的父亲还在，它等父亲被收时再走。
    assert orphans({("1/1", object()), ("1/1/1", object())}) == ["1/1"]
    # 父 kernel 还在：不是孤儿；顶层的 kernel 从来不是。号不再发给别人，目录里有父号，就是它的那一个父亲。
    assert orphans({("1", object()), ("1/1", object()), ("2", object())}) == []


async def test_a_working_directory_must_be_there(tmp_path: Path, daemon, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "file").touch()
    monkeypatch.setenv("HOME", str(tmp_path))
    async with _daemon(daemon) as (runtime, keeper, client):
        with pytest.raises(NoDirectoryError, match="nowhere 不存在"):
            await runtime.submit(keeper.create, "a", str(tmp_path / "nowhere"))
        with pytest.raises(NoDirectoryError, match="file 不是目录"):
            await runtime.submit(keeper.create, "a", "~/file")
        # 被拒的不占号；~ 是家目录。
        assert (await runtime.submit(keeper.create, "a", "~")).value == "1"
        assert (await (await client.get("1")).snapshot())["cwd"] == str(tmp_path)
