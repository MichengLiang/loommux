"""监督看已经提交的状态（:ref:`监督看已经提交的状态`）：起真实的守护者与 kernel。"""

import json
import logging
from collections.abc import Callable
from pathlib import Path
from queue import Empty
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from becoming import becomes
from jupyter_client.asynchronous.client import AsyncKernelClient
from keepers import DaemonFactory
from logbook import records, written

import loommux
from loommux.contract import logs
from loommux.keeper.kernel_object.kernel import Kernel
from loommux.keeper.life import process


async def test_a_bad_reply_is_not_a_timeout_even_if_the_process_status_is_unknown(
    daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    reply = {"parent_header": {}, "content": {"status": "error", "why": "拒绝申请"}}
    monkeypatch.setattr(AsyncKernelClient, "get_control_msg", AsyncMock(return_value=reply))
    monkeypatch.setattr(process.native, "gone", Mock(side_effect=OSError("读不到进程")))
    async with daemon() as hosted:
        handle = await hosted.client.get(await hosted.create())
        state = await becomes(handle, lambda row: row["status"] == "failed")
    assert "拒绝申请" in state["error"] and "没有收到回答" not in state["error"]
    [(_, failure)] = written(caplog, "kernel.launch_failed")
    assert (failure["stage"], failure["process_state"]) == ("open_subshell", "unknown")
    assert "读不到进程" in caplog.text


@pytest.mark.parametrize("stage", ["open_subshell", "kernel_info"])
async def test_the_same_empty_reply_says_which_request_went_unanswered(
    stage: str, daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    startup = tmp_path / "marker.py"
    startup.write_text("import os\nos.write(2, b'not-a-diagnostic')\n")
    receive = AsyncKernelClient.get_control_msg
    clock = Mock(monotonic=Mock(return_value=10.0))
    monkeypatch.setattr(process, "time", clock)
    steps = ["spawn", "channels", "ready", "boundary", "open_subshell"]
    if stage == "kernel_info":
        steps.append(stage)

    dropped = "create_subshell_reply" if stage == "open_subshell" else "kernel_info_reply"

    async def missing(client: AsyncKernelClient, **options: Any) -> dict[str, Any]:
        reply = await receive(client, **options)
        if reply["msg_type"] == dropped:
            clock.monotonic.return_value += 3.25
            raise Empty
        return reply

    monkeypatch.setattr(AsyncKernelClient, "get_control_msg", missing)
    async with daemon(startup=[startup]) as hosted:
        handle = await hosted.client.get(await hosted.create())
        state = await becomes(handle, lambda row: row["status"] == "failed")
    [failure] = records(caplog, "kernel.launch_failed")
    line = logs.JsonFormatter("守护者").format(failure)
    assert "not-a-diagnostic" not in line
    event = json.loads(line)
    assert "Empty" in event["traceback"]
    fields = event["fields"]
    assert fields["stage"] == stage
    assert fields["stage_seconds"] == {**dict.fromkeys(steps, 0.0), stage: 3.25}
    assert (fields["seconds"], fields["error_type"], fields["process_state"]) == (3.25, "Empty", "alive")
    label = "申请子壳" if stage == "open_subshell" else "查询版本"
    assert state["error"] == f"{label}时没有收到回答（本步 3.250 秒）；Empty"


async def test_a_failure_keeps_its_own_timings_when_the_next_launch_loses_its_directory(
    daemon: DaemonFactory, tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "gone"
    directory.mkdir()

    async def late(_client: AsyncKernelClient, **_options: Any) -> None:
        raise RuntimeError("握手失败")

    def broken() -> None:
        raise OSError("边界复查也失败")

    with caplog.at_level(logging.INFO):
        async with daemon() as hosted:
            other = await hosted.kernel()
            with monkeypatch.context() as patch:
                patch.setattr(AsyncKernelClient, "wait_for_ready", late)
                patch.setattr(process.enclosures[hosted.keeper.boundary], "unstarted_reason", broken)
                handle = await hosted.client.get(await hosted.create(cwd=directory))
                failed = await becomes(handle, lambda row: row["status"] == "failed")
            assert "握手失败" in failed["error"] and "边界复查也失败" in caplog.text
            directory.rmdir()
            await handle.restart()
            state = await becomes(handle, lambda row: row["status"] == "failed")
            assert "创建进程" in state["error"] and "FileNotFoundError" in state["error"]
            assert (await loommux.cell(other, "40+2")).output.strip() == "42"
            directory.mkdir()
            await handle.restart()
            restarted = await becomes(handle, lambda row: row["status"] != "restarting")
            assert restarted["status"] == "idle" and restarted["error"] is None, restarted["error"]
    (_, first), (_, second) = written(caplog, "kernel.launch_failed")
    assert (first["launch"], first["stage"], first["stale"]) == (1, "ready", False)
    assert "recheck" in first["stage_seconds"]
    assert (second["launch"], second["stage"], second["stale"]) == (2, "spawn", False)
    assert list(second["stage_seconds"]) == ["spawn"]
    assert second["process_state"] == "not_started"
    assert len(written(caplog, "kernel.launched")) == 2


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
