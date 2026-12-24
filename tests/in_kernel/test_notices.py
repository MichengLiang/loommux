"""环境的话从哪里来（:ref:`环境的话：信封、上界与来源`）：起真实的守护者与 kernel。

``loommux.in_kernel.sideband`` 在 kernel 里给每一句补上说话的地方；越过上界时，报告凭它指到说话的那段代码。
"""

from pathlib import Path

import hypermorph
from becoming import becomes
from cells import ran
from keepers import KernelFactory

import loommux

# 一个环境工具：挂在 post_run_cell 上的钩子，照约定直接发消息（像体征那样，不导入 loommux）。
TOOL = """\
from IPython import get_ipython

def _say(info=None):
    text = " x" * 9000
    get_ipython().display_pub.publish({"application/vnd.workbench.notice": text, "text/plain": text})

def install():
    get_ipython().events.register("post_run_cell", _say)
"""


async def test_an_unregistered_hook_that_says_too_much_is_reported_with_the_place_it_spoke(
    tmp_path: Path, idle_kernel: KernelFactory
) -> None:
    (tmp_path / "noisy_tool.py").write_text(TOOL)
    async with idle_kernel() as build:
        await ran(build, f"import sys; sys.path.insert(0, {str(tmp_path)!r})\nimport noisy_tool")
        woke = await loommux.cell(build, "noisy_tool.install()\nprint('hi')", done_within=30)
        assert woke.output == "hi\n", woke
        (report,) = woke.notices
        lines = report.splitlines()
        assert lines[0].startswith("⚠ 环境的话越过上界：没有登记的说话者在这一格说了 9,000 token，上界 8,192（默认）"), report
        assert lines[1] == "说话的地方：" and lines[-1] == f'  File "{tmp_path / "noisy_tool.py"}", line 5, in _say', report
        # 框架的帧不在里面：报告指到工具，不指到 IPython 怎样把这句话送出去。
        # 包的帧按源码目录认：项目目录也叫 loommux，pytest 的临时目录就在它下面，按词认会把工具的那一帧也算进去。
        package = str(Path(loommux.__file__).parent)
        assert not any("site-packages" in line or package in line for line in lines), report
        page = repr(woke).splitlines()
        assert page[page.index("<notice>") + 1] == lines[0], repr(woke)


async def test_a_registered_speaker_is_named_and_points_at_where_it_registered(idle_kernel: KernelFactory) -> None:
    async with idle_kernel() as build:
        source = 'from loommux import speaker\nsay = speaker("训练进度", budget=100)\nsay(" x" * 60)\nsay(" y" * 60)'
        woke = await loommux.cell(build, source, done_within=30)
        (report,) = woke.notices
        lines = report.splitlines()
        assert lines[0] == ("⚠ 环境的话越过上界：「训练进度」在这一格说了 120 token，上界 100（登记时给的）；它在这一格说的话没有留下。"), (
            report
        )
        assert lines[lines.index("说话的地方：") + 1].endswith(", line 4, in <module>"), report
        assert lines[lines.index("登记的地方：") + 1].endswith(", line 2, in <module>"), report

        # 上界以内的话照常留下，一句一条。
        quiet = await loommux.cell(build, 'say = speaker("短话", budget=100)\nsay("一")\nsay("二")', done_within=30)
        assert quiet.notices == ["一", "二"], quiet


async def test_the_environment_says_for_each_word_whether_it_calls(idle_kernel: KernelFactory) -> None:
    source = """from loommux import notify, speaker
notify("要紧的")
notify("平常的", wakes=False)
say = speaker("体征", wakes=False)
say("平静")
say("内存告急", wakes=True)"""
    async with idle_kernel() as build:
        woke = await loommux.cell(build, source, done_within=30)
        assert {word["text"]: word["wakes"] for word in woke.state["notices"]} == {
            "要紧的": True,
            "平常的": False,
            "平静": False,
            "内存告急": True,
        }, woke


async def test_a_cell_nobody_came_back_to_is_brought_up_on_the_next_page(idle_kernel: KernelFactory) -> None:
    # loommux#040，从头到尾走一遍：闹钟先响，走开，环境又说了一句，格子跑完，没有回来看就交下一格。
    async with idle_kernel() as build:
        source = "import anyio, loommux\nawait anyio.sleep(1)\nloommux.notify('走开以后说的')\nprint('跑完了')"
        early = await loommux.cell(build, source, done_within=0.3)
        assert early.reason == "overdue" and early.notices == [], repr(early)
        await loommux.wait(build, loommux.is_idle, on=lambda state: state["status"], done_within=10, longest_quiet=10)
        read = await loommux.cell(build, "1 + 1", done_within=30)
        assert read.notices == [], repr(read)
        # 上面那次 wait 画了它跑完的样子，所以不提。这一次真的没有人回来看。
        await loommux.cell(build, source, done_within=0.3)
        await hypermorph.wait(build, loommux.is_idle, timeout=10, silence=10)
        late = await loommux.cell(build, "Out[3]", done_within=30)
        lines = repr(late).splitlines()
        assert lines[lines.index("<notice>") + 1 :] == [
            "↩ In [3] 跑完了，你还没看过：输出在 Out[3]。它那一页上还有这些话：",
            "走开以后说的",
            "</notice>",
        ], repr(late)


async def test_a_watch_that_speaks_while_no_cell_runs_is_heard_once_on_the_next_page(idle_kernel: KernelFactory) -> None:
    # 后台的活常在没有格子在跑时说话：监视结束时，交它的人多半正在想下一步（loommux#021）。话放进信箱，在他的下一页上，只画一次。
    # 没人等到它的结局，本子也在下一页上送一封 📬（:ref:`约定与安灯：活过了等待的监视`）。
    async with idle_kernel() as build:
        source = (
            "import anyio, loommux\n"
            "async def late():\n    await anyio.sleep(1)\n    loommux.notify('late 说完了')\n"
            "watches.start('late', late());"
        )
        # 闹钟先响，不等它；它在这一格之后、下一格之前结束。
        await loommux.cell(build, source, done_within=0.3)
        # 不经 loommux.wait 等：它交回的就是一页，话会画在那上面。
        await becomes(build, loommux.watch_finished("late"))
        heard = await loommux.cell(build, "1 + 1", done_within=30)
        assert heard.output == "2\n" and heard.notices == ["late 说完了"], heard
        lines = repr(heard).splitlines()
        assert lines[lines.index("<notice>") + 1 :] == ["late 说完了", lines[-2], "</notice>"], repr(heard)
        assert lines[-2].startswith("📬 watch late · "), repr(heard)
        # 同一格再画一次，话不再重复。给立即成立的条件：主壳空着，不点名的 wait 没有可等的，也是当场回来。
        back = await loommux.wait(build, lambda state: True, done_within=10)
        assert back.output == "2\n" and back.notices == [], repr(back)
        after = await loommux.cell(build, "loommux.notify('这一格说的')", done_within=30)
        assert after.notices == ["这一格说的"] and "📬" not in repr(after), repr(after)
        again = await loommux.cell(build, "2 + 2", done_within=30)
        assert again.notices == [], again
