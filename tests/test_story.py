"""旅程进门禁：子进程跑 story/journey.py（与 just story 同一个入口），每一幕带断言，非零退出就把它说的交出来。

旅程走的是在 IPython 里托管的那条路（docs/how-to/host.rst：Workbench 托管守护者、隔着门观察、只有 Bash 的命令行、守护进程被 SIGKILL），它坏了要有人知道
（:ref:`门禁`）。它是一条长路，失败时指不到合同；各条合同另有自己的测试。
"""

import subprocess
import sys
from pathlib import Path

import pytest
from project import ROOT

STORY = ROOT / "story" / "journey.py"
# 旅程 2026-12-01 单独跑约 33 s；门禁里与 8 个 worker 争用机器，just stress 只给两个核。这个时限只防挂住：等到点还没走完，
# 把它已经说的交出来，看停在哪一幕。
STORY_SECONDS = 240


# 估 30 秒：十几幕，每幕起一台真 kernel、起一次命令行或等一个闹钟。预算留到三倍多；240 秒只防挂住。
@pytest.mark.fail_slow("100s")
@pytest.mark.integration
@pytest.mark.timeout(STORY_SECONDS + 30)
def test_the_story_walks_through(tmp_path: Path) -> None:
    # 旅程最后断言当前目录里没有多出文件；项目根有别的测试与覆盖率在写，所以让它在自己的目录里走。
    try:
        done = subprocess.run(
            [sys.executable, str(STORY)], cwd=tmp_path, capture_output=True, text=True, timeout=STORY_SECONDS, check=False
        )
    except subprocess.TimeoutExpired as hung:
        said = hung.stdout.decode() if isinstance(hung.stdout, bytes) else (hung.stdout or "")
        pytest.fail(f"旅程 {STORY_SECONDS} s 没有走完，停在：\n{said[-3000:]}")
    assert done.returncode == 0, f"{done.stdout[-3000:]}\n--- stderr ---\n{done.stderr[-3000:]}"
    assert "十四幕与尾声走完" in done.stdout, done.stdout[-1000:]
