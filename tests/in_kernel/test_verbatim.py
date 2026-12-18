"""交来的源码原样执行：IPython 的会话提示符剥离不改写 cell magic 的正文与字符串。

见 :ref:`交来的就是要跑的：不剥提示符`。起真实的守护者与 kernel。

证明的规格：:ref:`kernel 进程 <loommux 规格::kernel 进程>`、:ref:`loommux 规格::kernel 里`。
"""

from becoming import becomes
from keepers import DaemonFactory

import loommux

# 补丁的上下文行：一个空格，加上 docstring 里缩进的一段 doctest。
DOCTEST = "     >>> f(1)\n     ... more\n"
MAGIC_BODY = f"%%bash\ncat <<'EOF'\n{DOCTEST}EOF\n"
# 赋值的三引号字符串：IPython 9 的剥离只放过开头那一行在引号前只剩字符串前缀的。
ASSIGNED = f'doc = """\n{DOCTEST}"""\nprint(doc, end="")\n'


async def test_prompts_in_magic_bodies_and_strings_arrive_as_written(daemon: DaemonFactory) -> None:
    async with daemon() as hosted:
        build = await hosted.kernel()
        for life in (1, 2):
            assert (await loommux.cell(build, MAGIC_BODY, done_within=30)).output == DOCTEST, life
            assert (await loommux.cell(build, ASSIGNED, done_within=30)).output == "\n" + DOCTEST, life
            # 格子头照旧化掉，正文照原文。
            headed = await loommux.cell(build, f"%%loommux --full-output\n{ASSIGNED}", done_within=30)
            assert headed.output == "\n" + DOCTEST, life
            # 粘贴的会话记录不再被剥成代码：当场一个 SyntaxError。
            pasted = await loommux.cell(build, ">>> 1 + 1", done_within=30)
            assert "SyntaxError" in pasted.output, (life, pasted)

            # 重启是新的一生，扩展重新加载。
            await build.restart()
            await becomes(build, loommux.is_idle)
