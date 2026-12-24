"""kernel 里的监视（:ref:`loommux 规格::kernel 里`）：出错、取消、返回值、同名再登记与约错时间。起真守护者与 kernel。

这几段原先只有旅程走到（:ref:`门禁`）；旅程是一条长路，失败时指不到合同，所以各有一条。

证明的规格：:ref:`旁路消息`。
"""

import importlib.util
import logging
import re
from pathlib import Path

import anyio
import pytest
from becoming import becomes, ended
from cells import ran
from gates import GateFactory
from keepers import KernelFactory
from logbook import written

import loommux
from loommux.in_kernel.prelude import watches as watches_module
from loommux.keeper.life import process
from loommux.observer.conditions import moment

# 监视模块的源文件：回溯里不该有它的帧。按模块找，不写字面的路径：文件挪了位置，写死的路径会让断言永远成立。
_SPEC = importlib.util.find_spec("loommux.in_kernel.prelude.watches")
assert _SPEC is not None and _SPEC.origin is not None
WATCHES = _SPEC.origin


async def test_a_watch_that_raises_ends_in_error_and_its_traceback_starts_in_the_registered_code(idle_kernel: KernelFactory) -> None:
    source = "async def job():\n    raise RuntimeError('boom 7')\nwatches.start('w', job())"
    async with idle_kernel() as build:
        woke = await loommux.cell(build, source, watches=("w",), done_within=20, longest_quiet=20)
        assert woke.reason == "reached", woke
        watch = woke.state["watches"]["w"]
        assert (watch["status"], watch["error"]) == ("error", "RuntimeError: boom 7"), watch
        # 回溯从被登记的那段代码起：监视自己的 await 那一帧不说任何事，不在里面。
        text = loommux.as_text(watch["output"])
        assert "in job" in text and "RuntimeError: boom 7" in text, text
        assert WATCHES not in text, text


async def test_a_watch_that_exits_or_raises_keyboard_interrupt_ends_in_error_and_the_kernel_lives_on(idle_kernel: KernelFactory) -> None:
    # 这两种从任务里抛出时，asyncio 把它们抛出事件循环，原来整台 kernel 随之退出（loommux#018）。
    async with idle_kernel() as build:
        for name, raised in (("exits", "SystemExit(3)"), ("stops", "KeyboardInterrupt()")):
            source = f"async def job():\n    raise {raised}\nwatches.start({name!r}, job())"
            woke = await loommux.cell(build, source, watches=(name,), done_within=20, longest_quiet=20)
            assert woke.state["watches"][name]["status"] == "error", woke
            # cell 在监视结束时就醒（wait -n），登记它的那一格可能还差一点收尾：等它空闲再交下一格。
            await becomes(build, loommux.is_idle)
        assert [woke.state["watches"][name]["error"] for name in ("exits", "stops")] == ["SystemExit: 3", "KeyboardInterrupt: "]
        assert (await loommux.cell(build, "print('kernel 还在')", done_within=20)).output == "kernel 还在\n"
        assert (
            await loommux.cell(build, "async def ok():\n    return 7\nwatches.start('ok', ok());", watches=("ok",), done_within=20)
        ).state["watches"]["ok"]["status"] == "ok"


async def test_a_cancelled_watch_ends_cancelled_and_wakes_whoever_waits_for_it(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # 监视停在一扇永远不开的门上：它只会因为取消而结束。
    never = gate("never")
    async with idle_kernel() as build:
        # background=True：此刻不等它。登记的那一格会等普通监视，这个监视有意不结束，那一格就要等满闹钟才回来（loommux#044）。
        await ran(build, f"{never.job}\nwatches.start('w', job(), background=True, done_within=600)")
        woken: list[loommux.Wakeup] = []

        async def waits() -> None:
            woken.append(await loommux.wait(build, watches=["w"], done_within=20, longest_quiet=20))

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(waits)
            # 等的一方先等上，再取消：取消发生在它开始等之后。取消在主壳里做：监视跑在 kernel 主线程的事件循环上。
            await anyio.wait_all_tasks_blocked()
            await ran(build, "watches['w'].cancel()")
        (woke,) = woken
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["error"]) == ("cancelled", None), woke


async def test_a_watch_whose_wait_is_already_over_when_cancelled_still_ends_cancelled(idle_kernel: KernelFactory) -> None:
    # 它等的事恰好在取消之前完成：取消推迟到下一次回调，协程先走完、不再经过 await。请求一发出就算数，
    # 照被取消结束，交回的值不显示（loommux#048）。两步写在同一格里，取消请求时协程已被唤醒、还没轮到它跑。
    async with idle_kernel() as build:
        await ran(
            build,
            "import asyncio\n到了 = asyncio.Event()\nasync def job():\n    await 到了.wait()\n    return '不该显示'\n"
            "watches.start('w', job(), background=True, done_within=600);",
        )
        await ran(build, "到了.set()\nwatches['w'].cancel()")
        woke = await loommux.wait(build, watches=["w"], done_within=20, longest_quiet=20)
        assert woke.reason == "reached", woke
        watch = woke.state["watches"]["w"]
        assert (watch["status"], watch["error"]) == ("cancelled", None), woke
        assert "不该显示" not in loommux.as_text(watch["output"]), woke


async def test_a_watch_cancelled_from_a_look_ends_without_anything_else_waking_the_main_loop(idle_kernel: KernelFactory) -> None:
    # 前台忙着时，看一眼是唯一能去取消监视的地方；它在子壳的线程里跑，监视在主线程的事件循环上（loommux#010）。
    # 监视等 sleep_forever，不用闸门：闸门每 10 毫秒叫醒一次主循环，取消就搭了它的便车。取消以后也不再交格子。
    async with idle_kernel() as build:
        # background=True：此刻不等它（loommux#044）。
        await ran(build, "import anyio\nwatches.start('w', anyio.sleep_forever(), background=True, done_within=600);")
        looked = await loommux.look(build, "watches['w'].cancel()", done_within=20)
        assert looked.state["glance"]["status"] == "ok", looked
        woke = await loommux.wait(build, watches=["w"], done_within=20, longest_quiet=20)
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["error"]) == ("cancelled", None), woke


async def test_a_watch_started_from_a_look_is_refused_and_the_main_shells_watches_still_run(idle_kernel: KernelFactory) -> None:
    # 看一眼在子壳的线程里跑。在那里登记，根任务会挂到子壳的循环上，此后主壳登记的监视都没有地方跑（loommux#020）。
    tried = "async def job():\n    print('看一眼里')\ntry:\n    watches.start('look', job())\nexcept RuntimeError as refused:\n    print(type(refused).__name__)"
    async with idle_kernel() as build:
        looked = await loommux.look(build, tried, done_within=20)
        assert looked.output == "RuntimeError\n", looked
        woke = await loommux.cell(
            build, "async def job():\n    print('主壳里')\nwatches.start('w', job())", watches=("w",), done_within=10, longest_quiet=10
        )
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["output"]) == ("ok", ["主壳里\n"]), woke
        assert "look" not in woke.state["watches"], woke


async def test_a_watch_that_returns_a_value_shows_it(idle_kernel: KernelFactory) -> None:
    source = "async def job():\n    return 41 + 1\nwatches.start('w', job())"
    async with idle_kernel() as build:
        woke = await loommux.cell(build, source, watches=("w",), done_within=20, longest_quiet=20)
        assert woke.reason == "reached", woke
        assert (woke.state["watches"]["w"]["status"], woke.state["watches"]["w"]["output"]) == ("ok", ["42\n"]), woke


async def test_a_name_still_running_is_refused_and_the_refused_coroutine_is_closed(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    held = gate("held")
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
        # background=True：此刻不等它（loommux#044）。
        await ran(build, f"{held.job}\nwatches.start('w', job(), background=True, done_within=600)")
        try:
            refused = await ran(build, again)
            assert refused.output == "监视 'w' 还在运行：先取消它，或者换一个名字\n[]\n", refused
            assert refused.state["watches"]["w"]["status"] == "running", refused
        finally:
            held.open()
        done = await loommux.wait(build, watches=["w"], done_within=20, longest_quiet=20)
        assert done.reason == "reached" and done.state["watches"]["w"]["status"] == "ok", done


async def test_a_watch_kept_for_later_does_not_hold_its_cell_and_can_be_kept_again(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # :ref:`约定与安灯：活过了等待的监视`：带约定的此刻不等，登记它的那一格照常回来；改约在 kernel 里说。
    held = gate("held")
    async with idle_kernel() as build:
        try:
            woke = await loommux.cell(
                build, f"{held.job}\nwatches.start('later', job(), background=True, done_within=90);", done_within=8, longest_quiet=8
            )
            # 普通监视会让这一格等到闹钟响；带约定的不拖住它。
            assert woke.reason == "reached", woke
            assert woke.state["watches"]["later"]["kind"] == "appointment", woke
            # 改约到此刻：从下一页起它就是待处理，每一页都亮 ⏰。
            moved = await ran(build, "watches['later'].background(0)")
            # 改约它的那一格刚把它交代过，那一页上不亮。
            assert "⏰" not in repr(moved), moved
            nudged = await loommux.cell(build, "1 + 1", done_within=8)
            assert "⏰ watch later" in repr(nudged), nudged
            # 在一格里取消：取消要等这一格跑完才落地，可请求一发出就算处理过，那一页上不亮。
            stopped = await loommux.cell(build, "watches['later'].cancel()", done_within=8)
            assert "⏰" not in repr(stopped), stopped
        finally:
            held.open()


async def test_a_start_with_a_senseless_appointment_is_refused_and_leaves_nothing_behind(idle_kernel: KernelFactory) -> None:
    # 每种写法用自己的名字：前一种若留下了登记，后一种不会因为撞上同名的而碰巧也抛 ValueError。
    tried = (
        "import inspect\n"
        "async def nothing():\n    pass\n"
        "wrong = {\n"
        "    'both': {'background': True, 'done_within': 1, 'service': True},\n"
        "    'served': {'done_within': 5, 'service': True},\n"
        "    'negative': {'background': True, 'done_within': -1},\n"
        "    'unborn': {'elapsed': -1},\n"
        "    'infinite': {'background': True, 'done_within': float('inf')},\n"
        "    'nan': {'background': True, 'done_within': float('nan')},\n"
        "    'bool': {'background': True, 'done_within': True},\n"
        "    'text': {'background': True, 'done_within': '90'},\n"
        "    'unsaid': {'background': True},\n"
        "    'alone': {'done_within': 90},\n"
        "    'seconds': {'background': 90},\n"
        "    'unknown': {'later': 90},\n"
        "}\n"
        "for name, kwargs in wrong.items():\n"
        "    job = nothing()\n"
        "    try:\n        watches.start(name, job, **kwargs)\n        said = 'accepted'\n"
        "    except Exception as error:\n        said = type(error).__name__\n"
        "    print(name, said, inspect.getcoroutinestate(job))\n"
        "print(watches)"
    )
    async with idle_kernel() as build:
        refused = await ran(build, tried)
        # 交来的协程已经关掉：不会再有人等它，留着不关，回收它时解释器报“从未被等待”。
        assert refused.output.splitlines() == [
            "both ValueError CORO_CLOSED",
            "served ValueError CORO_CLOSED",
            "negative ValueError CORO_CLOSED",
            "unborn ValueError CORO_CLOSED",
            "infinite ValueError CORO_CLOSED",
            "nan ValueError CORO_CLOSED",
            "bool ValueError CORO_CLOSED",
            "text ValueError CORO_CLOSED",
            # 预估写成对工作的断言：background 是决定、done_within 是预估，两样分开写。
            "unsaid ValueError CORO_CLOSED",
            "alone ValueError CORO_CLOSED",
            "seconds TypeError CORO_CLOSED",
            "unknown TypeError CORO_CLOSED",
            "Watches()",
        ], refused
        # 守护者那一侧也没有听说过它们。
        assert refused.state["watches"] == {}, refused


async def test_a_watch_on_something_already_under_way_counts_from_when_that_began(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    """页上的耗时是读的人估下一次的依据：跟着一件早就在跑的事，从那件事开始算；约好的时刻仍从登记这一刻算（loommux#062）。"""

    opens = gate("opens")
    async with idle_kernel() as build:
        await ran(build, f"{opens.job}\nwatches.start('w', job(), background=True, done_within=600, elapsed=300)")
        watch = (await build.snapshot()).to_dict()["watches"]["w"]
        assert 895 < (moment(watch["remind"]) - moment(watch["started"])).total_seconds() < 905, watch
        # 登记不久，页上写的却是三百多秒。
        running = await loommux.wait(build, watches=["w"], done_within=0.2)
        assert re.match(r"watch w · 30\d\.\d s · 还在跑", repr(running)), running
        opens.open()
        ended = await loommux.wait(build, watches=["w"], done_within=20, longest_quiet=20)
        assert re.match(r"watch w · 3\d\d\.\d s", repr(ended)) and ended.reason == "reached", ended


async def test_a_senseless_new_appointment_is_refused_and_changes_no_watch(idle_kernel: KernelFactory) -> None:
    tried = (
        "wrong = [(later, -1), (later, float('inf')), (later, float('nan')), (later, True), (later, '90'), (web, 5), (ended, 5)]\n"
        "for watch, seconds in wrong:\n"
        "    try:\n        watch.background(seconds)\n        said = 'accepted'\n"
        "    except Exception as error:\n        said = type(error).__name__\n"
        "    print(watch, repr(seconds), said)"
    )
    async with idle_kernel() as build:
        # 已经结束的那一个，名字随后给了 later：改约只认名字，替它发出去的约会落到正在跑的同名监视头上。
        await ran(build, "async def nothing():\n    pass\nended = watches.start('later', nothing());")
        source = (
            "import anyio\n"
            "later = watches.start('later', anyio.sleep_forever(), background=True, done_within=600)\n"
            "web = watches.start('web', anyio.sleep_forever(), service=True)"
        )
        before = (await ran(build, source)).state["watches"]
        assert {name: (watch["status"], watch["kind"]) for name, watch in before.items()} == {
            "later": ("running", "appointment"),
            "web": ("running", "service"),
        }, before
        refused = await ran(build, tried)
        assert refused.output.splitlines() == [
            "<Watch 'later' running> -1 ValueError",
            "<Watch 'later' running> inf ValueError",
            "<Watch 'later' running> nan ValueError",
            "<Watch 'later' running> True ValueError",
            "<Watch 'later' running> '90' ValueError",
            "<Watch 'web' running> 5 ValueError",
            "<Watch 'later' ok> 5 ValueError",
        ], refused
        # 约好的时刻、谁改的约，都还是原来的。
        assert refused.state["watches"] == before, refused


async def test_a_bare_wait_after_a_watch_was_left_running_waits_for_it(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # loommux#053：主壳空着时不点名的 wait 原来当场醒来，交回上一页，放到后台的那一个不等。
    opens = gate("opens")
    async with idle_kernel() as build:
        await ran(build, f"{opens.job}\nwatches.start('w', job(), background=True, done_within=600)")
        woken: list[loommux.Wakeup] = []

        async def waits() -> None:
            woken.append(await loommux.wait(build, done_within=20, longest_quiet=20))

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(waits)
            await anyio.wait_all_tasks_blocked()
            opens.open()
        (woke,) = woken
        assert woke.reason == "reached", woke
        assert woke.watches == ("w",) and woke.picked, woke
        assert woke.state["watches"]["w"]["status"] == "ok", woke


async def test_a_bare_wait_after_a_watch_ended_between_two_calls_tells_its_ending(idle_kernel: KernelFactory, gate: GateFactory) -> None:
    # loommux#055：它在两次调用之间结束，不点名的 wait 原来交回上一页原样，结局到下一格才以 📬 送到。
    opens = gate("opens")
    async with idle_kernel() as build:
        await ran(build, f"{opens.job}\nwatches.start('w', job(), background=True, done_within=600)")
        opens.open()
        await becomes(build, lambda state: state["watches"]["w"]["status"] == "ok")
        woke = await loommux.wait(build, done_within=20, longest_quiet=20)
        assert woke.reason == "reached" and woke.watches == ("w",), woke
        assert repr(woke).startswith("watch w · "), woke
        # 结局只送一次：这一页画了它，下一格的页不再送。
        assert "📬" not in repr(await ran(build, "1 + 1"))


async def test_a_watch_still_running_gets_to_its_finally_when_the_kernel_is_taken_away(tmp_path: Path, idle_kernel: KernelFactory) -> None:
    """收场写在 ``finally`` 里，按文档教的：重启、回收时跑得到，前台正忙时也是。使用者另用了 ``watches`` 这个名字，登记过的照旧收场。"""

    source = f"""
import anyio, pathlib, time
async def train():
    try:
        await anyio.sleep_forever()
    finally:
        # 收场要等一会儿的，照 anyio 的写法屏蔽取消。
        with anyio.CancelScope(shield=True):
            await anyio.sleep(0.5)
        pathlib.Path({str(tmp_path / "saved")!r}).write_text('epoch 7')
watches.start('train', train(), background=True, done_within=600)
watches = None
"""
    async with idle_kernel() as build:
        await ran(build, source)
        await build.submit("while True: time.sleep(0.05)")
        await becomes(build, lambda state: state["cell"]["status"] == "running")
        await build.recycle()
        await ended(build)
    assert (tmp_path / "saved").read_text() == "epoch 7"


async def test_a_watch_that_swallows_its_cancellation_is_not_waited_for_past_the_bound(
    idle_kernel: KernelFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(process, "LEAVE_SECONDS", 0.5)
    monkeypatch.setattr(process, "FOLLOW_SECONDS", 0.2)
    source = """
import asyncio
async def stubborn():
    while True:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            pass
watches.start('stubborn', stubborn(), background=True, done_within=600);
"""
    async with idle_kernel() as build:
        await ran(build, source)
        await build.recycle()
        await ended(build, within=10)
    assert [(fields["left"], fields["killed"]) for _, fields in written(caplog, "kernel.ended")] == [(False, 1)]


def test_a_service_given_done_within_is_told_it_is_a_service() -> None:
    # 服务不会自己结束，没有“做完”可以预估；原来报的是写给普通监视的那一句（“此刻就等的监视由登记它的那一格等”），读的人照着改不对。
    with pytest.raises(ValueError, match="服务不写 done_within"):
        watches_module._appointment(False, 5, True, {})
