"""环境的话从哪里来（docs/explanation/design.rst 的“环境的话：信封、上界与来源”）：起真实的守护者与 kernel。

``kernel_wait.sideband`` 在 kernel 里给每一句补上说话的地方；越过上界时，报告凭它指到说话的那段代码。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime

import kernel_wait

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


@asynccontextmanager
async def _kernel(tmp_path: Path) -> AsyncIterator[ObjectHandle[Any]]:
    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        yield build


# 一个环境工具：挂在 post_run_cell 上的钩子，照约定直接发消息（像体征那样，不导入 kernel-wait）。
TOOL = """\
from IPython import get_ipython

def _say(info=None):
    text = " x" * 9000
    get_ipython().display_pub.publish({"application/vnd.workbench.notice": text, "text/plain": text})

def install():
    get_ipython().events.register("post_run_cell", _say)
"""


async def test_an_unregistered_hook_that_says_too_much_is_reported_with_the_place_it_spoke(tmp_path: Path) -> None:
    (tmp_path / "noisy_tool.py").write_text(TOOL)
    async with _kernel(tmp_path) as build:
        await kernel_wait.cell(build, f"import sys; sys.path.insert(0, {str(tmp_path)!r})\nimport noisy_tool", timeout=30)
        woke = await kernel_wait.cell(build, "noisy_tool.install()\nprint('hi')", timeout=30)
        assert woke.output == "hi\n", woke
        (report,) = woke.notices
        lines = report.splitlines()
        assert lines[0].startswith("⚠ 环境的话越过上界：没有登记的说话者在这一格说了 9,000 token，上界 8,192（默认）"), report
        assert lines[1] == "说话的地方：" and lines[-1] == f'  File "{tmp_path / "noisy_tool.py"}", line 5, in _say', report
        # 框架的帧不在里面：报告指到工具，不指到 IPython 怎样把这句话送出去。
        assert not any("site-packages" in line or "kernel_wait" in line for line in lines), report
        page = repr(woke).splitlines()
        assert page[page.index("<notice>") + 1] == lines[0], repr(woke)


async def test_a_registered_speaker_is_named_and_points_at_where_it_registered(tmp_path: Path) -> None:
    async with _kernel(tmp_path) as build:
        source = 'from kernel_wait import speaker\nsay = speaker("训练进度", budget=100)\nsay(" x" * 60)\nsay(" y" * 60)'
        woke = await kernel_wait.cell(build, source, timeout=30)
        (report,) = woke.notices
        lines = report.splitlines()
        assert lines[0] == ("⚠ 环境的话越过上界：「训练进度」在这一格说了 120 token，上界 100（登记时给的）；它在这一格说的话没有留下。"), (
            report
        )
        assert lines[lines.index("说话的地方：") + 1].endswith(", line 4, in <module>"), report
        assert lines[lines.index("登记的地方：") + 1].endswith(", line 2, in <module>"), report

        # 上界以内的话照常留下，一句一条。
        quiet = await kernel_wait.cell(build, 'say = speaker("短话", budget=100)\nsay("一")\nsay("二")', timeout=30)
        assert quiet.notices == ["一", "二"], quiet
