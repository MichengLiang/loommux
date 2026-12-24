"""一组 kernel（:ref:`一组 kernel：号就是组，回收带走子树`）：号就是组，回收带走子树；号按申请的先后发，只用一次。

前几条起真实的守护者与 kernel；最后一条用替身核对连带回收的规则本身：它只看此刻目录里有没有父 kernel 的号。父 kernel 回收
开始以后才开出来的孩子，这个时机在真实的守护者里很难恰好撞上，规则对它是同一句话。

证明的规格：:ref:`一组 kernel <对象 daemon::一组 kernel>`、:ref:`对象 daemon`。
"""

import logging
import time
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from becoming import becomes, ended
from hypermorph import ObjectHandle
from keepers import DaemonFactory, unasked
from logbook import written

import loommux
from loommux.contract import names
from loommux.contract.refusals import NoDirectoryError, NoParentError
from loommux.keeper.daemon_object import Daemon
from loommux.keeper.life import process
from loommux.keeper.life.supervision import _orphans


def test_a_number_is_its_parents_number_and_its_own_place_under_it() -> None:
    assert [names.child_of(None, 7), names.child_of("7", 2), names.child_of("7/2", 1)] == ["7", "7/2", "7/2/1"]
    assert [names.parent_of(kernel) for kernel in ("7", "7/2", "7/2/1")] == [None, "7", "7/2"]


async def test_numbers_go_by_asking_order_are_never_reused_and_children_count_under_their_parent(daemon: DaemonFactory) -> None:
    async with daemon() as hosted:
        assert await hosted.create("主") == "1"
        assert await hosted.create("跑测试", parent="1") == "1/1"
        # 描述可以相同：它不参与寻址。
        assert await hosted.create("跑测试", parent="1") == "1/2"
        assert await hosted.create("孙", parent="1/2") == "1/2/1"
        assert (await (await hosted.client.get("1/2")).snapshot())["description"] == "跑测试"

        one = await hosted.client.get("1")
        await becomes(one, loommux.is_idle)
        await one.recycle()
        await ended(one)
        # 回收了的号不再发。
        with pytest.raises(NoParentError):
            await hosted.create("迟到的孩子", parent="1")
        assert await hosted.create("又一台") == "2"

        # 被拒的申请不占号：拿还没发出的 3 做父亲被拒，3 发出以后它的第一个孩子仍是 3/1。
        with pytest.raises(NoParentError):
            await hosted.create("早到的孩子", parent="3")
        assert await hosted.create("第三台") == "3"
        assert await hosted.create("孩子", parent="3") == "3/1"


def test_a_number_issued_in_a_transaction_that_did_not_commit_is_not_issued_again(tmp_path: Path) -> None:
    # 计数在事务外：打开对象失败、事务没有提交时，发出的号不收回，下一台照样往后数（号唯一、递增，不保证连续）。
    opened: list[str] = []

    def open_kernel(identity: str, _cwd: str, _description: str) -> None:
        opened.append(identity)
        if len(opened) == 1:
            raise RuntimeError("事务没有提交")

    keeper = Daemon(
        python="",
        boundary="systemd_scope",
        code="",
        refresh=unasked,
        startup=[],
        open_kernel=open_kernel,
        check_parent=lambda _parent: None,
    )
    with pytest.raises(RuntimeError):
        keeper.create("a", str(tmp_path))
    assert keeper.create("b", str(tmp_path)) == "2"
    assert opened == ["1", "2"]


async def test_the_number_is_the_group_and_recycling_takes_the_subtree(daemon: DaemonFactory) -> None:
    async with daemon() as hosted:
        a = await hosted.kernel("a")
        b = await hosted.kernel("b", parent="1")
        c = await hosted.kernel("c", parent="1/1")
        solo = await hosted.kernel("solo")
        assert [each.descriptor.object_id for each in (a, b, c, solo)] == ["1", "1/1", "1/1/1", "2"]

        # 重启与进程自己退出都不带走孩子：孩子属于父 kernel 这个对象，不属于它的某一次进程。
        await a.restart()
        await becomes(a, loommux.is_idle)
        await a.submit("import os; os._exit(3)")
        await becomes(a, lambda state: state["status"] == "dead")
        assert (await b.snapshot())["status"] == "idle" and (await c.snapshot())["status"] == "idle"

        # 回收 1：整棵子树随之回收，顶层的 2 不受影响。
        await _recycled_with_the_rest([a, b, c])
        assert (await solo.snapshot())["status"] == "idle"


async def _recycled_with_the_rest(family: Sequence[ObjectHandle[Any]]) -> None:
    """回收第一台，等一家都结束。先都等上再按：几台一起走，谁先走完说不准，走完了的再去等就找不到了。"""

    async with anyio.create_task_group() as waiting:
        for kernel in family:
            waiting.start_soon(ended, kernel)
        await anyio.wait_all_tasks_blocked()
        await family[0].recycle()


async def test_a_group_leaves_side_by_side(
    daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """父亲一开始回收，孩子就跟着开始：三层都等满期限时，一共只等一层的。"""

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(process, "LEAVE_SECONDS", 1)
    # 不理中断的死循环：打断不了，也就理不到请它退出的那一句。
    deaf = "import signal\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\nprint('deaf', flush=True)\nwhile True:\n    pass"
    async with daemon() as hosted:
        family = [await hosted.kernel("a"), await hosted.kernel("b", parent="1"), await hosted.kernel("c", parent="1/1")]
        for kernel in family:
            await kernel.submit(deaf)
            await becomes(kernel, lambda state: state["output"] == ["deaf\n"])
        started = time.monotonic()
        await _recycled_with_the_rest(family)
        took = time.monotonic() - started
        each = [fields["seconds"] for _, fields in written(caplog, "kernel.ended")]
        assert len(each) == 3 and min(each) >= 1
        assert took < sum(each)
        # 每个孩子跟着谁走，各说一次。
        assert [(fields["kernel"], fields["parent"]) for _, fields in written(caplog, "recycle.parent_gone")] == [
            ("1/1", "1"),
            ("1/1/1", "1/1"),
        ]


async def test_a_group_must_be_an_open_kernel(daemon: DaemonFactory) -> None:
    async with daemon() as hosted:
        with pytest.raises(NoParentError, match="没有号为 9 的 kernel"):
            await hosted.create("b", parent="9")
        # 写的不是号，三扇门的申请都在这里当场说出号怎样写；守护者与看板也在目录里，但它们的身份不是号，放不进它们的组。
        for wrong in ("build", "board"):
            with pytest.raises(NoParentError, match=f"'{wrong}' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2"):
                await hosted.create("b", parent=wrong)
        a = await hosted.kernel("a")
        await a.recycle()
        with pytest.raises(NoParentError, match="1 正在回收"):
            await hosted.create("b", parent="1")


def test_a_child_whose_parent_number_is_gone_is_an_orphan() -> None:
    objects = SimpleNamespace(get=lambda name, *, as_type, life: SimpleNamespace(name=name))

    def orphans(present: set[tuple[str, object]]) -> list[str]:
        return sorted(name for name, _life, _kernel in _orphans(objects, present))  # pyright: ignore[reportArgumentType]

    # 父 kernel 已经离开目录（孩子晚了一步才开出来，也是这个样子）；孙辈的父亲还在，它等父亲被收时再走。
    assert orphans({("1/1", object()), ("1/1/1", object())}) == ["1/1"]
    # 父 kernel 还在：不是孤儿；顶层的 kernel 从来不是。号不再发给别人，目录里有父号，就是它的那一个父亲。
    assert orphans({("1", object()), ("1/1", object()), ("2", object())}) == []


async def test_a_working_directory_must_be_there(tmp_path: Path, daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "file").touch()
    monkeypatch.setenv("HOME", str(tmp_path))
    async with daemon() as hosted:
        with pytest.raises(NoDirectoryError, match="nowhere 不存在"):
            await hosted.create("a", tmp_path / "nowhere")
        with pytest.raises(NoDirectoryError, match="file 不是目录"):
            await hosted.create("a", "~/file")
        # 被拒的不占号；~ 是家目录。
        assert await hosted.create("a", "~") == "1"
        assert (await (await hosted.client.get("1")).snapshot())["cwd"] == str(tmp_path)
