"""看一眼（docs/explanation/design.rst 的“看一眼”）：起真实的守护者与 kernel。

一眼走这一生的子壳：前台占着主线程时照样回答，不进 ``In``，``_`` 不变；子壳里先跑的一眼不夺走主线程的唤醒登记。
"""

import re
import time

import kernel_wait


async def test_a_look_answers_while_the_foreground_sleeps_and_leaves_no_trace(idle_kernel) -> None:
    async with idle_kernel() as build:
        assert (await kernel_wait.cell(build, "x = 41\nx")).output == "41\n"
        ticket = str(await build.submit("import time\ntime.sleep(5)"))
        running = await kernel_wait.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
        assert running.reason == "reached", running

        began = time.perf_counter()
        seen = await kernel_wait.look(build, "x + 1", timeout=4)
        # 前台还要睡几秒：一眼若排在它后面，要等到它睡完。
        assert time.perf_counter() - began < 2.5, seen
        assert seen.reason == "reached" and seen.state["glance"]["status"] == "ok", seen
        assert seen.output == "42\n" and seen.state["status"] == "busy"
        assert re.fullmatch(r"看一眼 · \d+ ms:", repr(seen).splitlines()[0]) and repr(seen).splitlines()[1] == "42", repr(seen)

        assert (await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=10)).reason == "reached"
        after = await kernel_wait.cell(build, "print([line for line in In[1:-1]], repr(_))")
        assert after.output == "['x = 41\\nx', 'import time\\ntime.sleep(5)'] 41\n", after


async def test_a_look_that_runs_first_in_a_life_leaves_the_wakeup_to_the_main_thread(idle_kernel) -> None:
    """唤醒在主线程的第一格之前登记；子壳里先跑的一眼若把它登记在子壳线程上，异步格子的中断就要等 30 秒睡完。"""

    async with idle_kernel() as build:
        assert (await kernel_wait.look(build, "1")).output == "1\n"
        ticket = str(await build.submit("import anyio\nawait anyio.sleep(30)"))
        running = await kernel_wait.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
        assert running.reason == "reached", running
        await build.interrupt()
        woke = await kernel_wait.wait(build, kernel_wait.cell_finished(ticket), timeout=2, silence=2)
        assert woke.reason == "reached", woke
        assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke
