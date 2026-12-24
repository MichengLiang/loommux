"""发出去的 wheel：装进工作台外一个全新的环境，起得来守护进程，交得了一格；带着的 shellwork 照 README 的开机文件开机就在。

见 :ref:`只进发出去的 wheel`。
"""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path

import pytest
from project import ROOT

WARM = runpy.run_path(str(ROOT / "scripts/warm_cache.py"))


# 验收自己走多久为止（scripts/accept.py 的 --within）。只防挂住：闲时几秒，几个会话同时抢盘时建、装、起都会长好几倍（2026-12-25 全量里撞过 60 秒的默认时限，
# 单独再跑 13.7 秒）。
ACCEPT_SECONDS = 90


# 估 9 秒：建一次 wheel，建一个全新的环境、离线装进去，再起守护进程交一格、回收。预算留到四倍。
@pytest.mark.fail_slow("40s")
@pytest.mark.e2e
@pytest.mark.timeout(ACCEPT_SECONDS + 90)
def test_the_wheel_installs_outside_the_workbench_and_serves_a_cell(tmp_path: Path) -> None:
    python = _installed(_built(tmp_path / "dist"), tmp_path / "environment")
    # 走法在 scripts/accept.py，CI 与发布以后验的是同一份。不写 --page：页面是另建的产物，这里的源码树不一定建过。
    # -I：门禁量覆盖率时的 PYTHONPATH 不带进那个环境。时限交给它自己：到点它停下守护进程再退出，由 pytest 收掉它的话，守护进程会留在机器上。
    # 所以 pytest 的时限比它宽：多出来的给它停守护进程的 15 秒，与前面的建、装。
    accepted = subprocess.run(
        [str(python), "-I", str(ROOT / "scripts/accept.py"), "--within", str(ACCEPT_SECONDS)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    assert accepted.returncode == 0, accepted.stdout


def _built(directory: Path) -> Path:
    """离线建 wheel（直接从源码树）：构建后端从 uv 缓存来。"""

    built = subprocess.run(
        ["uv", "build", "--wheel", "--offline", "--out-dir", str(directory)], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    _cached(built)
    return next(directory.glob("*.whl"))


def _installed(wheel: Path, directory: Path) -> Path:
    """建一个全新的环境，离线装进 wheel 与锁里的第三方依赖，交回它的解释器。不把工作区成员交给解析器：副本就在 wheel 里。"""

    subprocess.run(["uv", "venv", "-q", "--python", sys.executable, str(directory)], check=True, timeout=30)
    python = directory / "bin/python"
    constraints = WARM["export_lock_constraints"](directory.parent / "constraints.txt")
    installed = subprocess.run(
        ["uv", "pip", "install", "--offline", "--python", str(python), "--constraint", str(constraints), str(wheel)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    _cached(installed)
    return python


def _cached(done: subprocess.CompletedProcess[str]) -> None:
    if done.returncode != 0 and "network was disabled" in done.stderr:
        pytest.fail(
            f"uv 缓存里缺冒烟要的构建后端或锁定版本：在项目目录运行 just warm-cache（要联网）补齐缓存，再重跑。\n{done.stderr}",
            pytrace=False,
        )
    assert done.returncode == 0, done.stdout + done.stderr
