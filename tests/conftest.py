"""全部测试共用的配置：守卫、后端与托管守护者的夹具。

分层、守卫与判据见 docs/explanation/testing.rst。
"""

import os
from pathlib import Path

import pytest

# 三道守卫来自工作区共用的 testguards（项目自己的事实写在 pyproject 的 pytest 配置里）。keepers 是托管守护者的夹具：
# 它要从 testguards.tiers 取 tier 声明层级，所以排在守卫后面，由 pytest 按这个顺序导入。
# gates 是闸门：一格在 kernel 里等测试放行。
pytest_plugins = ["testguards.tiers", "testguards.leaks", "testguards.residue", "keepers", "gates"]

# 测试起的 kernel 趁活着写下覆盖数据的钩子（它的 sitecustomize 写着为什么）。
_KERNEL_COVERAGE = str(Path(__file__).parent / "support" / "kernel_coverage")


def pytest_configure(config: pytest.Config) -> None:
    # 只在量覆盖率时（门禁的 --cov，docs/explanation/testing.rst 的“覆盖率”）放上 PYTHONPATH：just t、just test 起的 kernel
    # 与守护进程照日常的样子跑。主控先设，pytest-xdist 的 worker 与它们起的子进程都继承；worker 再走到这里时已经在了。
    if not getattr(config.option, "cov_source", None) or getattr(config.option, "no_cov", False):
        return
    paths = [path for path in os.environ.get("PYTHONPATH", "").split(os.pathsep) if path]
    if _KERNEL_COVERAGE not in paths:
        os.environ["PYTHONPATH"] = os.pathsep.join([_KERNEL_COVERAGE, *paths])


# 只跑 asyncio：jupyter_client 的异步接口建在 asyncio 上，守护者的宿主必须跑 asyncio（docs/explanation/design.rst 的约束表）。
@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
