"""``obj?`` 与 ``obj??`` 的说明交到那一页（kernel-wait#014）：起真实的守护者与 kernel。

说明在 kernel 里打印成标准输出，所以醒来那一页、``Outputs`` 与一眼都拿得到同一份（:ref:`存：一串分段`）。

证明的规格：:ref:`kernel 里 <kernel-wait 规格::kernel 里>`、:ref:`kernel 进程 <kernel-wait 规格::kernel 进程>`。
"""

import kernel_wait

_DEFINED = 'def described():\n    """这是 described 的说明。"""\n    return 1\n'


async def test_a_question_mark_in_a_cell_lands_on_the_page_and_in_outputs(idle_kernel) -> None:
    async with idle_kernel() as build:
        assert (await kernel_wait.cell(build, _DEFINED)).state["cell"]["status"] == "ok"
        woke = await kernel_wait.cell(build, "described?")
        assert "这是 described 的说明。" in repr(woke), woke
        source = await kernel_wait.cell(build, "described??")
        # 原文带着 IPython 的语法高亮（转义码）；读的人看到的是剥过的那一页。
        assert "def described():" in repr(source), source
        kept = await kernel_wait.cell(build, 'print("这是 described 的说明。" in Outputs[2], "def described():" in Outputs[3])')
        assert kept.output == "True True\n", kept


async def test_a_question_mark_in_a_look_belongs_to_the_look(idle_kernel) -> None:
    async with idle_kernel() as build:
        assert (await kernel_wait.cell(build, _DEFINED)).state["cell"]["status"] == "ok"
        seen = await kernel_wait.look(build, "described?")
        assert "这是 described 的说明。" in repr(seen), seen
        # 一眼不进历史：说明只在这一眼的输出里，前台那一格（定义它的那一格）不多出这份字。
        assert "这是 described 的说明。" not in kernel_wait.as_text(seen.state["output"]), seen.state["output"]
