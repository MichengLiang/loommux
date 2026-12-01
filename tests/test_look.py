"""看一眼（docs/explanation/design.rst 的“看一眼”）：起真实的守护者与 kernel。

一眼走这一生的子壳：前台占着主线程时照样回答，不进 ``In``，``_`` 不变；子壳里先跑的一眼不夺走主线程的唤醒登记。
"""

import re

import anyio

import kernel_wait


async def test_a_look_answers_while_the_foreground_holds_the_main_thread_and_leaves_no_trace(idle_kernel, gate) -> None:
    held = gate("foreground")
    async with idle_kernel() as build:
        assert (await kernel_wait.cell(build, "x = 41\nx")).output == "41\n"
        # 前台一直占着主线程，直到测试放行：“一眼不排在它后面”于是是一个先后事实，不是秒数。一眼若走主壳，它要等前台
        # 结束，而前台等门开：时限到点也回不来。
        foreground = held.holds
        ticket = str(await build.submit(foreground))
        running = await kernel_wait.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
        assert running.reason == "reached", running
        try:
            seen = await kernel_wait.look(build, "x + 1", timeout=20, silence=20)
            assert seen.reason == "reached" and seen.state["glance"]["status"] == "ok", seen
            assert seen.output == "42\n" and seen.state["status"] == "busy" and seen.state["cell"]["status"] == "running", seen
            assert re.fullmatch(r"看一眼 · \d+ ms:", repr(seen).splitlines()[0]) and repr(seen).splitlines()[1] == "42", repr(seen)
        finally:
            held.open()
        assert (await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=10)).reason == "reached"
        after = await kernel_wait.cell(build, "print([line for line in In[1:-1]], repr(_))")
        expected = ["x = 41\nx", foreground.rstrip("\n")]
        assert after.output == f"{expected!r} 41\n", after


async def test_a_look_that_runs_first_in_a_life_leaves_the_wakeup_to_the_main_thread(idle_kernel) -> None:
    """唤醒在主线程的第一格之前登记；子壳里先跑的一眼若把它登记在子壳线程上，异步格子的中断就叫不醒事件循环。"""

    async with idle_kernel() as build:
        assert (await kernel_wait.look(build, "1")).output == "1\n"
        ticket = str(await build.submit("import anyio\nprint('parked', flush=True)\nawait anyio.sleep_forever()"))
        parked = await kernel_wait.wait(build, lambda state: "parked" in state["output"], timeout=10)
        assert parked.reason == "reached", parked
        # 让事件循环安静一会儿再中断：没有唤醒时，中断要等循环被别的事叫醒；格子刚打印完，循环还有事在办，中断照样很快
        # 生效，缺陷现不了形（2026-12-01 实测：去掉唤醒扩展，打印完立刻中断 0.15 s 生效，安静 0.5 s 后卡满时限）。这段窗口是
        # 被测的条件，不是在等别的任务（docs/explanation/testing.rst 的“判据只取决于被测的树”第 4 条）。
        await anyio.sleep(0.5)
        await build.interrupt()
        # 格子永远等着：没有唤醒，中断就一直生效不了。时限只防挂住，正确的实现约 0.15 s。
        woke = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=10, silence=10)
        assert woke.reason == "reached", woke
        assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke
