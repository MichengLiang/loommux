"""cell 等这一格登记的监视、格子头（:ref:`格子头：提交与等待写在一起`）：起真实的守护者与 kernel。

证明的规格：:ref:`旁路消息`。
"""

import re

from keepers import KernelFactory

import loommux


async def test_a_cell_that_registers_a_watch_ends_at_once_and_the_call_waits_for_the_watch(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        source = "import anyio\nasync def job():\n    await anyio.sleep(1.5)\n    print('done')\nwatches.start('test', job())"
        woke = await loommux.cell(build, source, watches=("test",), done_within=20, longest_quiet=10)
        assert woke.reason == "reached", woke
        assert woke.state["cell"]["status"] == "ok"
        assert woke.state["watches"]["test"] == {
            "status": "ok",
            "output": ["done\n"],
            "error": None,
            "ticket": woke.ticket,
            "full_output": False,
            "started": woke.state["watches"]["test"]["started"],
            "finished": woke.state["watches"]["test"]["finished"],
            "asleep": 0,
            # 普通监视：约定是登记它的那一格结束的时刻；它在两格之间结束，结局归下一格；这一页画了它，随后才记下送到了。
            "kind": "plain",
            "remind": woke.state["cell"]["finished"],
            "belongs": None,
            "delivered": False,
            "reminded_by": None,
            "cancelling": False,
            "moved": None,
        }
        watch = woke.state["watches"]["test"]
        assert watch["started"] is not None and watch["finished"] > watch["started"]
        assert repr(woke).splitlines()[-2][:11] == "watch test ", repr(woke)
        # 写了 20 秒、监视一两秒就跑完：第一行并排写出预计与估大了几倍（:ref:`醒来那一页：一行元信息，下面原样`）。
        assert re.fullmatch(r"watch test · \d+\.\d s · 预计 20 s · 估大了 \d+ 倍:", repr(woke).splitlines()[-2]), repr(woke)
        assert repr(woke).splitlines()[-1] == "done", repr(woke)

        # 同一个名字下已经有结束了的那一个：再交一格不登记新的，它不能把人叫醒成“结束了”，只能说没有登记。
        again = await loommux.cell(build, "1", watches=("test",), done_within=10)
        assert again.reason == "reached", again
        assert repr(again).splitlines()[-1] == "watch test · 这一格没有登记它"


async def test_a_finished_watch_leaves_the_kernel_object_and_the_registry_together(idle_kernel: KernelFactory) -> None:
    # 结束的监视过了它那一格退场，守护者那一侧的槽与 kernel 里的登记处一起；登记的人留着句柄，结局照旧在（:ref:`kernel 对象只放此刻`）。
    async with idle_kernel() as build:
        # 格子里结束：这一格等它结束才往下走。cell 在 quick 结束时就醒（wait -n），那一格还在睡，等它空闲。
        quick = "import anyio\nasync def quick():\n    return 7\nshort = watches.start('quick', quick())\nawait anyio.sleep(0.5)"
        await loommux.cell(build, quick, done_within=20)
        assert (await loommux.wait(build, loommux.is_idle, done_within=20)).state["watches"]["quick"]["status"] == "ok"
        # 两格之间结束：这一格登记完就结束，它半秒以后才结束。quick 归上一格，这一格交进来就退场。
        late = "async def late():\n    await anyio.sleep(0.5)\n    return 42\nkept = watches.start('late', late());"
        woke = await loommux.cell(build, late, done_within=20)
        assert sorted(woke.state["watches"]) == ["late"] and woke.state["watches"]["late"]["status"] == "ok", woke

        woke = await loommux.cell(build, "print(sorted(w.name for w in watches), kept.result, short.result)", done_within=20)
        # late 在两格之间结束，归这一格，还在；kernel 里的登记处与守护者一致。
        assert sorted(woke.state["watches"]) == ["late"], woke.state["watches"]
        assert woke.output == "['late'] 42 7\n", woke

        woke = await loommux.cell(build, "print([w.name for w in watches], kept.status, kept.result)", done_within=20)
        assert woke.state["watches"] == {}, woke.state["watches"]
        assert woke.output == "[] ok 42\n", woke
        woke = await loommux.cell(build, "watches['late']", done_within=20)
        assert "已经退场" in woke.output, woke


async def test_without_naming_a_cell_waits_for_the_watches_it_registered(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        source = "import anyio\nasync def job():\n    await anyio.sleep(1.5)\n    print('done')\nwatches.start('test', job());"
        woke = await loommux.cell(build, source, done_within=20, longest_quiet=10)
        assert woke.reason == "reached", woke
        assert woke.state["watches"]["test"]["status"] == "ok", woke
        assert woke.watches == ("test",)
        assert repr(woke).splitlines()[-2].startswith("watch test · "), repr(woke)
        assert repr(woke).splitlines()[-1] == "done", repr(woke)

        # 监视比闹钟慢：带着进度回来，监视照常跑。上一个监视的结局已经画在上一页上，这一页不再以信送一次。
        slow = "async def slow():\n    print('step 1')\n    await anyio.sleep(30)\nwatches.start('slow', slow());"
        early = await loommux.cell(build, slow, done_within=2, longest_quiet=10)
        assert early.reason == "overdue", early
        assert early.state["watches"]["slow"]["status"] == "running", early
        assert "还在跑" in repr(early).splitlines()[-2], repr(early)
        assert repr(early).splitlines()[-1] == "step 1", repr(early)


async def test_the_header_says_whom_to_wait_for_and_the_kernel_runs_the_body_as_the_cell(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        # 格子头不交给 IPython 解释：正文就是这一格本身，顶层 await 照常。
        source = (
            "%%loommux --watch test --done-within 20\n"
            "import anyio\n"
            "await anyio.sleep(0.1)\n"
            "async def job():\n"
            "    await anyio.sleep(1)\n"
            "    print('done')\n"
            "watches.start('test', job())"
        )
        woke = await loommux.cell(build, source)
        assert woke.reason == "reached", woke
        assert woke.state["cell"]["status"] == "ok" and woke.state["watches"]["test"]["status"] == "ok", woke
        assert re.fullmatch(r"watch test · (\d+ ms|\d+\.\d s)( · 预计 \d+ s · 估大了 \d+ 倍)?:", repr(woke).splitlines()[-2]), repr(woke)
        assert repr(woke).splitlines()[-1] == "done", repr(woke)

        # In[n] 里格子头是一个空行，行号仍按写下的格子数；进历史的原文带着它。
        number = woke.state["cell"]["number"]
        raw = f"get_ipython().history_manager.input_hist_raw[{number}]"
        seen = await loommux.cell(build, f"print(repr(In[{number}].splitlines()[0]))\nprint({raw} == {source!r})")
        assert seen.output == "''\nTrue\n", seen
