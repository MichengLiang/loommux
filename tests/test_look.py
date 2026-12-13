"""看一眼（:ref:`看一眼：不走格子的一扇门`）：起真实的守护者与 kernel。

一眼走这一生的子壳：前台占着主线程时照样回答，不进 ``In``，``_``、``Out`` 不变；子壳里先跑的一眼不夺走主线程的唤醒登记。

证明的规格：:ref:`命令 <kernel 对象::命令>`、:ref:`kernel 进程 <loommux 规格::kernel 进程>`。
"""

import re
from pathlib import Path
from typing import Any

import anyio
from hypermorph import ObjectHandle

import loommux

# 开机文件：带记号的格子在 pre_run_cell 里停住，等测试开门；这时它还没走到 run_cell 把 displayhook.exec_result 换成自己的那一步。
_HELD_BEFORE_RUNNING = """
import os as _os, time as _time

def _held(info):
    if "# held before running" in (info.raw_cell or ""):
        while not _os.path.exists({door!r}):
            _time.sleep(0.01)

get_ipython().events.register("pre_run_cell", _held)
"""


async def test_a_look_answers_while_the_foreground_holds_the_main_thread_and_leaves_no_trace(idle_kernel, gate) -> None:
    held = gate("foreground")
    async with idle_kernel() as build:
        assert (await loommux.cell(build, "x = 41\nx")).output == "41\n"
        # 前台一直占着主线程，直到测试放行：“一眼不排在它后面”于是是一个先后事实，不是秒数。一眼若走主壳，它要等前台
        # 结束，而前台等门开：时限到点也回不来。
        foreground = held.holds
        ticket = str(await build.submit(foreground))
        running = await loommux.wait(build, lambda state: state["cell"]["status"] == "running", timeout=10)
        assert running.reason == "reached", running
        try:
            seen = await loommux.look(build, "x + 1", timeout=20, silence=20)
            assert seen.reason == "reached" and seen.state["glance"]["status"] == "ok", seen
            assert seen.output == "42\n" and seen.state["status"] == "busy" and seen.state["cell"]["status"] == "running", seen
            assert re.fullmatch(r"看一眼 · \d+ ms:", repr(seen).splitlines()[0]) and repr(seen).splitlines()[1] == "42", repr(seen)
        finally:
            held.open()
        assert (await loommux.wait(build, loommux.cell_finished(ticket), timeout=10)).reason == "reached"
        after = await loommux.cell(build, "print([line for line in In[1:-1]], repr(_))")
        expected = ["x = 41\nx", foreground.rstrip("\n")]
        assert after.output == f"{expected!r} 41\n", after
        await _goes_on_recording(build)


async def _goes_on_recording(build: ObjectHandle[Any]) -> None:
    """看过以后：``Out`` 里只有格子的值，后面的表达式格子照常进 ``_`` 与 ``__``（loommux#027）。"""

    assert (await loommux.cell(build, "'next'")).output == "'next'\n"
    after = await loommux.cell(build, "print(list(Out.values()), _1, repr(_), repr(__))")
    assert after.output == "[41, 'next'] 41 'next' 41\n", after


async def test_a_look_at_an_idle_kernel_is_shown_and_recorded_nowhere(idle_kernel) -> None:
    async with idle_kernel() as build:
        assert (await loommux.cell(build, "41")).output == "41\n"
        assert (await loommux.look(build, "'glance'")).output == "'glance'\n"
        await _goes_on_recording(build)


async def test_a_look_that_starts_before_the_foreground_reaches_its_code_still_leaves_no_underscore(tmp_path: Path, daemon, gate) -> None:
    """loommux#008：前台一格还在 run_cell 的准备阶段时一眼开始执行，前台随后把 displayhook 共用的 exec_result 换成自己的，
    一眼的值填进前台的结果。``_`` 仍是前台上一格的。

    这个交错由几扇门确定地造出来：一眼先走到它的代码（开 looking），前台再走过准备阶段（开 prepared）、走到它的代码（开
    foreground_ran），一眼这才算出它的值。
    """

    prepared, looking, foreground_ran, done = gate("prepared"), gate("looking"), gate("foreground-ran"), gate("done")
    startup = tmp_path / "held_before_running.py"
    startup.write_text(_HELD_BEFORE_RUNNING.format(door=str(prepared.path)))
    async with daemon(startup=[startup]) as hosted:
        build = await hosted.kernel()
        assert (await loommux.cell(build, "x = 41\nx")).output == "41\n"
        foreground = f"# held before running\nopen({str(foreground_ran.path)!r}, 'w').close()\n" + done.holds
        ticket = str(await build.submit(foreground))
        glance = f"open({str(looking.path)!r}, 'w').close()\n" + foreground_ran.holds + "x + 1"
        seen: list[loommux.Wakeup] = []

        async def look() -> None:
            seen.append(await loommux.look(build, glance, timeout=20, silence=20))

        try:
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(look)
                with anyio.fail_after(20):
                    # 等一眼走到它的代码：门是它自己开的文件，外部状态，只能隔一会儿看一眼。
                    while not looking.path.exists():  # noqa: ASYNC110
                        await anyio.sleep(0.01)
                prepared.open()
            (woke,) = seen
            assert woke.reason == "reached" and woke.output == "42\n", woke
        finally:
            prepared.open()
            done.open()
        assert (await loommux.wait(build, loommux.cell_finished(ticket), timeout=10)).reason == "reached"
        after = await loommux.cell(build, "print(repr(_))")
        assert after.output == "41\n", after


async def test_a_look_that_runs_first_in_a_life_leaves_the_wakeup_to_the_main_thread(idle_kernel) -> None:
    """唤醒在主线程的第一格之前登记；子壳里先跑的一眼若把它登记在子壳线程上，异步格子的中断就叫不醒事件循环。

    见 :ref:`判据只取决于被测的树`。
    """

    async with idle_kernel() as build:
        assert (await loommux.look(build, "1")).output == "1\n"
        ticket = str(await build.submit("import anyio\nprint('parked', flush=True)\nawait anyio.sleep_forever()"))
        parked = await loommux.wait(build, lambda state: "parked" in loommux.as_text(state["output"]), timeout=10)
        assert parked.reason == "reached", parked
        # 让事件循环安静一会儿再中断：没有唤醒时，中断要等循环被别的事叫醒；格子刚打印完，循环还有事在办，中断照样很快
        # 生效，缺陷现不了形（2026-12-01 实测：去掉唤醒扩展，打印完立刻中断 0.15 s 生效，安静 0.5 s 后卡满时限）。这段窗口是
        # 被测的条件，不是在等别的任务。
        await anyio.sleep(0.5)
        await build.interrupt()
        # 格子永远等着：没有唤醒，中断就一直生效不了。时限只防挂住，正确的实现约 0.15 s。
        woke = await loommux.wait(build, loommux.cell_finished(ticket), timeout=10, silence=10)
        assert woke.reason == "reached", woke
        assert "CancelledError" in (woke.state["cell"]["error"] or ""), woke


async def test_a_looks_semicolon_is_its_own_not_the_last_cells(idle_kernel) -> None:
    """一眼的值显示与否只看这一眼自己的分号；IPython 读历史里最后一格，一眼不进历史，读到的是上一格前台格子（loommux#009）。"""

    async with idle_kernel() as build:
        assert (await loommux.cell(build, "x = 1;")).state["cell"]["status"] == "ok"
        assert (await loommux.look(build, "1 + 1")).output == "2\n"
        assert (await loommux.cell(build, "x = 2")).state["cell"]["status"] == "ok"
        assert (await loommux.look(build, "1 + 1;")).output == ""
        # 前台格子照旧：以分号结尾不显示；魔法命令转换以后才是 Python，分词不出错。
        assert (await loommux.cell(build, "3;")).output == ""
        assert (await loommux.look(build, "%pwd")).output.endswith("'\n")


async def test_a_look_leaves_the_foregrounds_figures_to_the_foreground(idle_kernel, gate) -> None:
    """前台画了图、还没结束时看一眼：图不进这一眼，前台的图也不被关掉，前台结束时由它冲出；一眼里 ``display(fig)`` 照常出图
    （loommux#013）。"""

    held = gate("foreground")
    async with idle_kernel() as build:
        assert (await loommux.cell(build, "import matplotlib.pyplot as plt", timeout=30)).state["cell"]["status"] == "ok"
        # 画完图再报一声，测试等到这一声才看：一眼开始时前台一定已经画了图，判据不靠前台跑得快慢。
        drawing = "fig = plt.figure(); plt.plot([1, 2, 3])\nprint('drawn', flush=True)\n" + held.holds + "print('open', plt.get_fignums())"
        ticket = str(await build.submit(drawing))
        drawn = await loommux.wait(build, lambda state: "drawn" in loommux.as_text(state["output"]), timeout=20)
        assert drawn.reason == "reached", drawn
        try:
            seen = await loommux.look(build, "1 + 1", timeout=20, silence=20)
            assert seen.parts == ["2\n"], seen
            shown = await loommux.look(build, "display(fig)", timeout=20, silence=20)
            (picture,) = [part for part in shown.parts if not isinstance(part, str)]
            assert picture["data"]["image/png"].startswith("iVBOR"), shown
        finally:
            held.open()
        done = await loommux.wait(build, loommux.cell_finished(ticket), timeout=20, silence=20)
        assert done.reason == "reached", done
        # 前台的图还开着，前台这一格结束时由主线程冲出，进它自己的输出。
        words, figure = done.parts
        assert words == "drawn\nopen [1]\n" and not isinstance(figure, str), done
        assert figure["data"]["image/png"].startswith("iVBOR"), done
