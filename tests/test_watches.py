"""kernel 里的监视（:ref:`loommux 规格::kernel 里`）：出错、取消、返回值与同名再登记。起真实的守护者与 kernel。

这几段原先只有旅程走到（:ref:`门禁`）；旅程是一条长路，失败时指不到合同，所以各有一条。

证明的规格：:ref:`旁路消息`。
"""

import importlib.util

import anyio

import loommux

# 监视模块的源文件：回溯里不该有它的帧。按模块找，不写字面的路径：文件挪了位置，写死的路径会让断言永远成立。
_SPEC = importlib.util.find_spec("loommux.in_kernel.watches")
assert _SPEC is not None and _SPEC.origin is not None
WATCHES = _SPEC.origin


async def test_a_watch_that_raises_ends_in_error_and_its_traceback_starts_in_the_registered_code(idle_kernel) -> None:
    source = "async def job():\n    raise RuntimeError('boom 7')\nwatches.start('w', job())"
    async with idle_kernel() as build:
        woke = await loommux.cell(build, source, watches=("w",), timeout=20, silence=20)
        assert woke.reason == "reached", woke
        watch = woke.state["watches"]["w"]
        assert (watch["status"], watch["error"]) == ("error", "RuntimeError: boom 7"), watch
        # 回溯从被登记的那段代码起：监视自己的 await 那一帧不说任何事，不在里面。
        text = loommux.as_text(watch["output"])
        assert "in job" in text and "RuntimeError: boom 7" in text, text
        assert WATCHES not in text, text


async def test_a_watch_that_exits_or_raises_keyboard_interrupt_ends_in_error_and_the_kernel_lives_on(idle_kernel) -> None:
    # 这两种从任务里抛出时，asyncio 把它们抛出事件循环，原来整台 kernel 随之退出（loommux#018）。
    async with idle_kernel() as build:
        for name, raised in (("exits", "SystemExit(3)"), ("stops", "KeyboardInterrupt()")):
            source = f"async def job():\n    raise {raised}\nwatches.start({name!r}, job())"
            woke = await loommux.cell(build, source, watches=(name,), timeout=20, silence=20)
            assert woke.state["watches"][name]["status"] == "error", woke
            # cell 在监视结束时就醒（wait -n），登记它的那一格可能还差一点收尾：等它空闲再交下一格。
            assert (await loommux.wait(build, loommux.is_idle, timeout=20)).reason == "reached"
        assert [woke.state["watches"][name]["error"] for name in ("exits", "stops")] == ["SystemExit: 3", "KeyboardInterrupt: "]
        assert (await loommux.cell(build, "print('kernel 还在')", timeout=20)).output == "kernel 还在\n"
        assert (await loommux.cell(build, "async def ok():\n    return 7\nwatches.start('ok', ok());", watches=("ok",), timeout=20)).state[
            "watches"
        ]["ok"]["status"] == "ok"


async def test_a_cancelled_watch_ends_cancelled_and_wakes_whoever_waits_for_it(idle_kernel, gate) -> None:
    # 监视停在一扇永远不开的门上：它只会因为取消而结束。
    never = gate("never")
    body = "\n".join(f"    {line}" for line in never.awaits.splitlines())
    async with idle_kernel() as build:
        # remind：此刻不等它。登记的那一格会等普通监视，这个监视有意不结束，那一格就要等满闹钟才回来（loommux#044）。
        registered = await loommux.cell(build, f"async def job():\n{body}\nwatches.start('w', job(), remind=600)", timeout=20)
        assert (registered.reason, registered.state["cell"]["status"]) == ("reached", "ok"), registered
        woken: list[loommux.Wakeup] = []

        async def waits() -> None:
            woken.append(await loommux.wait(build, watches=["w"], timeout=20, silence=20))

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(waits)
            # 等的一方先等上，再取消：取消发生在它开始等之后。取消在主壳里做：监视跑在 kernel 主线程的事件循环上。
            await anyio.wait_all_tasks_blocked()
            cancelled = await loommux.cell(build, "watches['w'].cancel()", timeout=20)
            assert cancelled.state["cell"]["status"] == "ok", cancelled
        (woke,) = woken
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["error"]) == ("cancelled", None), woke


async def test_a_watch_cancelled_from_a_look_ends_without_anything_else_waking_the_main_loop(idle_kernel) -> None:
    # 前台忙着时，看一眼是唯一能去取消监视的地方；它在子壳的线程里跑，监视在主线程的事件循环上（loommux#010）。
    # 监视等 sleep_forever，不用闸门：闸门每 10 毫秒叫醒一次主循环，取消就搭了它的便车。取消以后也不再交格子。
    async with idle_kernel() as build:
        # remind：此刻不等它（loommux#044）。
        registered = await loommux.cell(build, "import anyio\nwatches.start('w', anyio.sleep_forever(), remind=600);", timeout=20)
        assert (registered.reason, registered.state["cell"]["status"]) == ("reached", "ok"), registered
        looked = await loommux.look(build, "watches['w'].cancel()", timeout=20)
        assert looked.state["glance"]["status"] == "ok", looked
        woke = await loommux.wait(build, watches=["w"], timeout=20, silence=20)
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["error"]) == ("cancelled", None), woke


async def test_a_watch_started_from_a_look_is_refused_and_the_main_shells_watches_still_run(idle_kernel) -> None:
    # 看一眼在子壳的线程里跑。在那里登记，根任务会挂到子壳的循环上，此后主壳登记的监视都没有地方跑（loommux#020）。
    tried = "async def job():\n    print('看一眼里')\ntry:\n    watches.start('look', job())\nexcept RuntimeError as refused:\n    print(type(refused).__name__)"
    async with idle_kernel() as build:
        looked = await loommux.look(build, tried, timeout=20)
        assert looked.output == "RuntimeError\n", looked
        woke = await loommux.cell(
            build, "async def job():\n    print('主壳里')\nwatches.start('w', job())", watches=("w",), timeout=10, silence=10
        )
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["output"]) == ("ok", ["主壳里\n"]), woke
        assert "look" not in woke.state["watches"], woke


async def test_a_watch_that_returns_a_value_shows_it(idle_kernel) -> None:
    source = "async def job():\n    return 41 + 1\nwatches.start('w', job())"
    async with idle_kernel() as build:
        woke = await loommux.cell(build, source, watches=("w",), timeout=20, silence=20)
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["output"]) == ("ok", ["42\n"]), woke


async def test_a_name_still_running_is_refused_and_the_refused_coroutine_is_closed(idle_kernel, gate) -> None:
    held = gate("held")
    body = "\n".join(f"    {line}" for line in held.awaits.splitlines())
    # 第二次登记被拒；被拒的协程若没关掉，回收它时解释器报“从未被等待”。在同一格里回收并收下警告，看有没有。
    again = (
        "import gc, warnings\n"
        "with warnings.catch_warnings(record=True) as caught:\n"
        "    warnings.simplefilter('always')\n"
        "    try:\n"
        "        watches.start('w', job())\n"
        "    except ValueError as refused:\n"
        "        print(refused)\n"
        "    gc.collect()\n"
        "print([str(w.message) for w in caught if 'never awaited' in str(w.message)])"
    )
    async with idle_kernel() as build:
        # remind：此刻不等它（loommux#044）。
        first = await loommux.cell(build, f"async def job():\n{body}\nwatches.start('w', job(), remind=600)", timeout=20)
        assert (first.reason, first.state["cell"]["status"]) == ("reached", "ok"), first
        try:
            refused = await loommux.cell(build, again, timeout=20)
            assert refused.state["cell"]["status"] == "ok", refused
            assert refused.output == "监视 'w' 还在运行：先取消它，或者换一个名字\n[]\n", refused
            assert refused.state["watches"]["w"]["status"] == "running", refused
        finally:
            held.open()
        done = await loommux.wait(build, watches=["w"], timeout=20, silence=20)
        assert done.reason == "reached" and done.state["watches"]["w"]["status"] == "ok", done


async def test_a_watch_kept_for_later_does_not_hold_its_cell_and_can_be_kept_again(idle_kernel, gate) -> None:
    # :ref:`约定与安灯：活过了等待的监视`：带约定的此刻不等，登记它的那一格照常回来；改约与服务在 kernel 里说。
    held = gate("held")
    body = "\n".join(f"    {line}" for line in held.awaits.splitlines())
    async with idle_kernel() as build:
        try:
            woke = await loommux.cell(build, f"async def job():\n{body}\nwatches.start('later', job(), remind=90);", timeout=8, silence=8)
            # 普通监视会让这一格等到闹钟响；带约定的不拖住它。
            assert woke.reason == "reached", woke
            assert woke.state["watches"]["later"]["kind"] == "appointment", woke
            # 改约到此刻：从下一页起它就是待处理，每一页都亮 ⏰。
            moved = await loommux.cell(build, "watches['later'].remind(0)", timeout=8)
            assert moved.state["cell"]["status"] == "ok", moved
            # 改约它的那一格刚把它交代过，那一页上不亮。
            assert "⏰" not in repr(moved), moved
            nudged = await loommux.cell(build, "1 + 1", timeout=8)
            assert "⏰ watch later" in repr(nudged), nudged
            # 在一格里取消：取消要等这一格跑完才落地，可请求一发出就算处理过，那一页上不亮。
            stopped = await loommux.cell(build, "watches['later'].cancel()", timeout=8)
            assert "⏰" not in repr(stopped), stopped
        finally:
            held.open()
        refused = (
            "async def nothing():\n    pass\n"
            "for kwargs in ({'remind': 1, 'service': True}, {'remind': -1}, {'remind': float('inf')}):\n"
            "    try:\n        watches.start('bad', nothing(), **kwargs)\n"
            "    except ValueError as error:\n        print(type(error).__name__)\n"
            "try:\n    watches.start('svc', nothing(), service=True).remind(5)\n"
            "except ValueError as error:\n    print('service', type(error).__name__)"
        )
        said = await loommux.cell(build, refused, timeout=8)
        assert said.output == "ValueError\nValueError\nValueError\nservice ValueError\n", said
