"""监督看已经提交的状态（:ref:`监督看已经提交的状态`）：起真实的守护者与 kernel。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from keepers import DaemonFactory

import loommux
from loommux.keeper.kernel_object.kernel import Kernel


async def test_a_rolled_back_submit_leaves_nothing_for_the_supervisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daemon: DaemonFactory
) -> None:
    """Hypermorph#112 的同一种造法：submit 照常改状态，再给一个字段非法值，物化失败，整个事务回滚；监督读不到这一格。"""

    async with daemon() as hosted:
        runtime = hosted.runtime
        build = await hosted.kernel()
        before = await runtime.snapshot("1")

        submit: Callable[..., Any] = Kernel.submit

        def then_fail(self: Kernel, source: str) -> str:
            ticket = submit(self, source)
            self.pid = "不是整数"  # type: ignore[assignment]  # 物化时注解检查失败，整个事务回滚
            return ticket

        monkeypatch.setattr(Kernel, "submit", then_fail)
        with pytest.raises(Exception, match="pid"):
            await build.submit("open('touched', 'w').close()")
        monkeypatch.undo()
        after = await runtime.snapshot("1")
        assert (after.version, after["status"], after["cell"]) == (before.version, "idle", None)

        woke = await loommux.cell(build, "print('after')", done_within=30)
        assert (woke.state["cell"]["status"], woke.output) == ("ok", "after\n")
        assert not (tmp_path / "touched").exists()
