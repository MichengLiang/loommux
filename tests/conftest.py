"""全部测试共用的配置：守卫、后端与托管守护者的夹具。

分层、守卫与判据见 docs/explanation/testing.rst。

见 :ref:`覆盖率`。
"""

import os
from pathlib import Path

import pytest

# 四道守卫来自工作区共用的 testguards（项目自己的事实写在 pyproject 的 pytest 配置里）；world 给标了 own_world 的测试一个自己的进程世界
# （docs/explanation/testing.rst 的“会收进程的代码怎样测”）。keepers 是托管守护者的夹具：
# 它要从 testguards.tiers 取 tier 声明层级，所以排在守卫后面，由 pytest 按这个顺序导入。
# gates 是闸门：一格在 kernel 里等测试放行。homes 核对每条测试放对了地方，它要看 testguards 补上的层级。
pytest_plugins = ["testguards.tiers", "testguards.leaks", "testguards.residue", "testguards.world", "keepers", "gates", "homes"]

# 各平台译本自己的测试只在那个平台上点名跑，带着自己的 pytest 配置（tests/platforms/macos/pytest.ini）；Linux 的门禁不收它们。
collect_ignore = ["platforms/macos"]

# 测试起的 kernel 趁活着写下覆盖数据的钩子（它的 sitecustomize 写着为什么）。
_KERNEL_COVERAGE = str(Path(__file__).parent / "support" / "kernel_coverage")


def pytest_configure(config: pytest.Config) -> None:
    # 只在量覆盖率时（门禁的 --cov）放上 PYTHONPATH：just t、just test 起的 kernel
    # 与守护进程照日常的样子跑。主控先设，pytest-xdist 的 worker 与它们起的子进程都继承；worker 再走到这里时已经在了。
    if not getattr(config.option, "cov_source", None) or getattr(config.option, "no_cov", False):
        return
    paths = [path for path in os.environ.get("PYTHONPATH", "").split(os.pathsep) if path]
    if _KERNEL_COVERAGE not in paths:
        os.environ["PYTHONPATH"] = os.pathsep.join([_KERNEL_COVERAGE, *paths])


@pytest.fixture
def anyio_backend() -> str:
    """只跑 asyncio：jupyter_client 的异步接口建在 asyncio 上，守护者的宿主必须跑 asyncio（:ref:`约束 <守护者与它的对象：托管、此刻、读者与监督::约束>`）。"""
    return "asyncio"
