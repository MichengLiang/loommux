"""kernel 对象：守卫的原话、状态的流转、槽位的覆盖、旧一生的结论（:ref:`loommux 规格::kernel 对象`）。

在本地 Runtime 里打开一个 Kernel，没有监督：命令只改状态，监督的结论与读者的事件由测试说出（``tests/support/puppets.py``）。

见 :ref:`交付：产出原样，交到读的人眼前那一次有上界`、:ref:`格子头：提交与等待写在一起`、:ref:`环境的话的上界`、:ref:`kernel 对象只放此刻`。

证明的规格：:ref:`状态 <kernel 对象::状态>`、:ref:`进程状态 <kernel 对象::进程状态>`、:ref:`命令 <kernel 对象::命令>`。
"""

from datetime import UTC, datetime

from puppets import puppet_kernel, state

from loommux.contract.events import CellFinished, CellMoved, WatchFinished, WatchMoved, WatchStarted
from loommux.observer import conditions


async def test_movement_redials_the_silence_of_the_one_it_belongs_to_and_adds_no_output() -> None:
    # 静默看的就是 cell_part 与 watch_part（:ref:`等待属于观察者`）：等着的事动了，只有它所属的那一部分变。
    at = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("wait()")
        await handle.look("wait()")
        await puppet.hears(WatchStarted("w", "cell-1", False))

        async def parts() -> tuple[object, ...]:
            now = await state(handle)
            assert now["output"] == now["glance_output"] == now["watches"]["w"]["output"] == []
            return conditions.cell_part(now), conditions.glance_part(now), conditions.watch_part("w")(now)

        before = await parts()
        for which, event in enumerate((CellMoved("cell-1", at), CellMoved("look-1", at), WatchMoved("w", at))):
            await puppet.hears(event)
            after = await parts()
            assert [old != new for old, new in zip(before, after, strict=True)] == [place == which for place in range(3)]
            before = after

        # 结束以后迟到的不记：没有人在等它了。
        await puppet.hears(CellFinished("cell-1", "ok", None), WatchFinished("w", "ok", None))
        before = await parts()
        await puppet.hears(CellMoved("cell-1"), WatchMoved("w"), CellMoved("cell-0"), WatchMoved("nobody"))
        assert await parts() == before
