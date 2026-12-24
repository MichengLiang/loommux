"""一生的起落：重启、回收、自己退出、没能启动，没跑完的当场记为丢了，旧一生迟到的话不算数。

证明的规格：:ref:`进程状态 <kernel 对象::进程状态>`、:ref:`状态 <kernel 对象::状态>`。
"""

from puppets import puppet_kernel, refused, state

from loommux.contract.events import CellOutput, CellRunning, WatchStarted


async def test_a_restart_loses_what_had_not_finished_at_once_and_the_new_life_starts_with_no_cell() -> None:
    # 重启与回收一样是使用者结束这一生的决定：按下的那一刻没跑完的就丢了，等它们的人随即醒来。新一生就绪时“最近一格”
    # 与“最近一眼”清空：这一生还没交过格子（loommux#011）。监视按名字留着，状态是 lost，点名等它的人读得到它丢了。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("await forever()")
        await puppet.hears(CellRunning("cell-1", 1), CellOutput("cell-1", "half\n"), WatchStarted("slow", None, False))
        await handle.look("progress")
        await handle.restart()
        now = await state(handle)
        assert (now["status"], now["launch"]) == ("restarting", 2)
        assert (now["cell"]["status"], now["glance"]["status"], now["watches"]["slow"]["status"]) == ("lost", "lost", "lost")
        # 丢了没有消息可取时刻：结束记的是按下重启的那一刻。
        assert now["cell"]["finished"] is not None and now["watches"]["slow"]["finished"] is not None
        assert "已经在重启" in await refused(handle.restart)
        await puppet.ready(2, 4343)
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"], now["output"], now["glance"], now["glance_output"], now["notices"]) == (
            "idle",
            4343,
            None,
            [],
            None,
            [],
            [],
        )
        assert now["watches"]["slow"]["status"] == "lost"


async def test_conclusions_and_events_of_an_earlier_launch_are_dropped() -> None:
    """重启以后旧一生迟到的结论与事件不改写新的一生；连按两次重启，第二次也认得出来。"""

    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("x")
        await handle.restart()
        await puppet.ready(1, 1111)
        await puppet.died("旧进程退出了")
        await puppet.hears(CellOutput("cell-1", "old\n"))
        now = await state(handle)
        assert (now["status"], now["launch"], now["pid"], now["output"], now["error"]) == ("restarting", 2, 4242, [], None)

        await puppet.ready(2, 2222)
        await handle.restart()
        await puppet.failed("旧的那次没能启动", launch=2)
        now = await state(handle)
        assert (now["status"], now["launch"], now["error"]) == ("restarting", 3, None)
        await puppet.ready(3, 3333)
        assert ((await state(handle))["status"], (await state(handle))["pid"]) == ("idle", 3333)


async def test_a_dead_kernel_takes_no_cells_until_it_is_restarted() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("import os; os._exit(3)")
        await puppet.died("进程自己退出了，退出码 3")
        now = await state(handle)
        assert (now["status"], now["pid"], now["cell"]["status"]) == ("dead", None, "lost")
        assert "kernel 的进程已经退出：restart 或 recycle" in await refused(handle.submit, "1")
        await handle.restart()


async def test_recycling_loses_what_had_not_finished_at_once() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.submit("await forever()")
        await puppet.hears(CellRunning("cell-1", 1), WatchStarted("slow", None, False))
        await handle.recycle()
        now = await state(handle)
        assert (now["status"], now["cell"]["status"], now["watches"]["slow"]["status"]) == ("stopping", "lost", "lost")
        assert now["cell"]["finished"] is not None


async def test_a_process_that_exits_while_the_kernel_is_recycled_leaves_it_recycling() -> None:
    # 回收已经提交、监督还没撤下退出的监听时，进程恰好自己退出：它仍在回收，不退回 dead 让守卫重新放行。
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.recycle()
        await puppet.died("进程退出了，退出码 0")
        now = await state(handle)
        assert (now["status"], now["pid"]) == ("stopping", None)
        assert "已经在回收" in await refused(handle.recycle)


async def test_a_kernel_that_could_not_start_says_why() -> None:
    async with puppet_kernel(ready=False) as puppet:
        handle = puppet.handle
        await puppet.failed("FileNotFoundError: /nowhere")
        now = await state(handle)
        assert (now["status"], now["error"]) == ("failed", "FileNotFoundError: /nowhere")
        assert "kernel 没能启动：restart 或 recycle" in await refused(handle.submit, "1")


async def test_a_restart_loses_a_look_that_had_not_finished() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.look("time.sleep(60)")
        await puppet.hears(CellRunning("look-1", 1))
        await handle.restart()
        assert (await state(handle))["glance"]["status"] == "lost"
        await puppet.ready(2, 4343)
        now = await state(handle)
        assert now["glance"] is None and now["status"] == "idle"
        # 票号重启不归零。
        assert await handle.look("1") == "look-2"


async def test_a_restart_whose_process_cannot_start_fails_and_can_be_restarted_again() -> None:
    async with puppet_kernel() as puppet:
        handle = puppet.handle
        await handle.restart()
        await puppet.failed("RuntimeError: systemd-run 开不了 scope", launch=2)
        now = await state(handle)
        assert (now["status"], now["launch"], now["error"]) == ("failed", 2, "RuntimeError: systemd-run 开不了 scope")
        await handle.restart()
        now = await state(handle)
        assert (now["status"], now["launch"]) == ("restarting", 3)
