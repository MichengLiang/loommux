"""监督看已经提交的状态（docs/explanation/design.rst 的“监督看已经提交的状态”）：起真实的守护者与 kernel。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypermorph import PythonClient, Runtime

import kernel_wait
from kernel_wait.kernel import Kernel

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def nobody_stops() -> None:
    pass


async def test_a_rolled_back_submit_leaves_nothing_for_the_supervisor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hypermorph#112 的同一种造法：submit 照常改状态，再给一个字段非法值，物化失败，整个事务回滚；监督读不到这一格。"""

    async with Runtime() as runtime, kernel_wait.daemon(runtime, nobody_stops) as keeper, PythonClient.local(runtime) as client:
        await runtime.submit(keeper.create, "build", str(tmp_path))
        build = await client.get("build")
        assert (await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)).reason == "reached"
        before = await runtime.snapshot("build")

        submit: Callable[..., Any] = Kernel.submit

        def then_fail(self: Kernel, source: str) -> str:
            ticket = submit(self, source)
            self.pid = "不是整数"  # type: ignore[assignment]  # 物化时注解检查失败，整个事务回滚
            return ticket

        monkeypatch.setattr(Kernel, "submit", then_fail)
        with pytest.raises(Exception, match="pid"):
            await build.submit("open('touched', 'w').close()")
        monkeypatch.undo()
        after = await runtime.snapshot("build")
        assert (after.version, after["status"], after["cell"]) == (before.version, "idle", None)

        woke = await kernel_wait.cell(build, "print('after')", timeout=30)
        assert (woke.state["cell"]["status"], woke.output) == ("ok", "after\n")
        assert not (tmp_path / "touched").exists()
