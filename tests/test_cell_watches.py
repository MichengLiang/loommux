"""cell 等这一格登记的监视、格子头（:ref:`格子头：提交与等待写在一起`）：起真实的守护者与 kernel。

证明的规格：:ref:`旁路消息`。
"""

import re

import kernel_wait


async def test_a_cell_that_registers_a_watch_ends_at_once_and_the_call_waits_for_the_watch(idle_kernel) -> None:
    async with idle_kernel() as build:
        source = "import anyio\nasync def job():\n    await anyio.sleep(1.5)\n    print('done')\nwatches.start('test', job())"
        woke = await kernel_wait.cell(build, source, watches=("test",), timeout=20, silence=10)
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
        }
        watch = woke.state["watches"]["test"]
        assert watch["started"] is not None and watch["finished"] > watch["started"]
        assert repr(woke).splitlines()[-2][:11] == "watch test ", repr(woke)
        assert repr(woke).splitlines()[-2].endswith(" s:") and repr(woke).splitlines()[-1] == "done", repr(woke)

        # 同一个名字下已经有结束了的那一个：再交一格不登记新的，它不能把人叫醒成“结束了”，只能说没有登记。
        again = await kernel_wait.cell(build, "1", watches=("test",), timeout=10)
        assert again.reason == "reached", again
        assert repr(again).splitlines()[-1] == "watch test · 这一格没有登记它"


async def test_without_naming_a_cell_waits_for_the_watches_it_registered(idle_kernel) -> None:
    async with idle_kernel() as build:
        source = "import anyio\nasync def job():\n    await anyio.sleep(1.5)\n    print('done')\nwatches.start('test', job());"
        woke = await kernel_wait.cell(build, source, timeout=20, silence=10)
        assert woke.reason == "reached", woke
        assert woke.state["watches"]["test"]["status"] == "ok", woke
        assert woke.watches == ("test",)
        assert repr(woke).splitlines()[-2].startswith("watch test · "), repr(woke)
        assert repr(woke).splitlines()[-1] == "done", repr(woke)

        # 监视比闹钟慢：带着进度回来，监视照常跑。
        slow = "async def slow():\n    print('step 1')\n    await anyio.sleep(30)\nwatches.start('slow', slow());"
        early = await kernel_wait.cell(build, slow, timeout=2, silence=10)
        assert early.reason == "timeout", early
        assert early.state["watches"]["slow"]["status"] == "running", early
        assert "还在跑" in repr(early).splitlines()[-2], repr(early)
        assert repr(early).splitlines()[-1] == "step 1", repr(early)


async def test_the_header_says_whom_to_wait_for_and_the_kernel_runs_the_body_as_the_cell(idle_kernel) -> None:
    async with idle_kernel() as build:
        # 格子头不交给 IPython 解释：正文就是这一格本身，顶层 await 照常。
        source = (
            "%%loommux --watch test --wait 20\n"
            "import anyio\n"
            "await anyio.sleep(0.1)\n"
            "async def job():\n"
            "    await anyio.sleep(1)\n"
            "    print('done')\n"
            "watches.start('test', job())"
        )
        woke = await kernel_wait.cell(build, source)
        assert woke.reason == "reached", woke
        assert woke.state["cell"]["status"] == "ok" and woke.state["watches"]["test"]["status"] == "ok", woke
        assert re.fullmatch(r"watch test · (\d+ ms|\d+\.\d s):", repr(woke).splitlines()[-2]), repr(woke)
        assert repr(woke).splitlines()[-1] == "done", repr(woke)

        # In[n] 里格子头是一个空行，行号仍按写下的格子数；进历史的原文带着它。
        number = woke.state["cell"]["number"]
        raw = f"get_ipython().history_manager.input_hist_raw[{number}]"
        seen = await kernel_wait.cell(build, f"print(repr(In[{number}].splitlines()[0]))\nprint({raw} == {source!r})")
        assert seen.output == "''\nTrue\n", seen
