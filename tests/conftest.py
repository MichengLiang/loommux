"""全部测试共用的配置：守卫、后端与托管守护者的夹具。

分层、守卫与判据见 docs/explanation/testing.rst。
"""

import pytest

# 三道守卫来自工作区共用的 testguards（项目自己的事实写在 pyproject 的 pytest 配置里）。keepers 是托管守护者的夹具：
# 它要从 testguards.tiers 取 tier 声明层级，所以排在守卫后面，由 pytest 按这个顺序导入。
# gates 是闸门：一格在 kernel 里等测试放行。
pytest_plugins = ["testguards.tiers", "testguards.leaks", "testguards.residue", "keepers", "gates"]


# 只跑 asyncio：jupyter_client 的异步接口建在 asyncio 上，守护者的宿主必须跑 asyncio（docs/explanation/design.rst 的约束表）。
@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
