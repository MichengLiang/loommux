"""守护者一侧写下的日志：kernel 对象上发生的事，一台的一生与守护者自己的收场。

见 :ref:`日志：发生过什么，写给看守的人与复盘的人`。
"""

import logging
import os
import signal
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from becoming import becomes
from keepers import DaemonFactory
from logbook import written
from puppets import puppet_kernel

import loommux
from loommux.contract import logs
from loommux.contract.events import CellFinished, CellRunning, Notice, WatchFinished, WatchStarted
from loommux.door.attendance import attending


async def test_a_kernel_object_writes_what_happens_to_it(caplog: pytest.LogCaptureFixture) -> None:
    # 没有进程的 kernel 对象：读者的事件由测试说出，与监督交来的一样。
    caplog.set_level(logging.INFO)
    start = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)
    async with puppet_kernel("7") as puppet:
        handle = puppet.handle
        ticket = str(await handle.submit("x = 1\nx"))
        await puppet.hears(CellRunning(ticket, 1, at=start), CellFinished(ticket, "ok", None, at=start + timedelta(seconds=1.5)))
        await handle.look("x")
        await puppet.hears(
            WatchStarted("train", ticket, False, at=start),
            WatchFinished("train", "ok", None, at=start + timedelta(seconds=2)),
            WatchStarted("crawl", None, False),
        )
        # 一个说话者越过它的上界：只记越线的那一刻，之后再说的不记。
        await puppet.hears(*[Notice("内存紧，" * 20, speaker="体征", budget=5)] * 3)
        await handle.set_description("改跑测试")
        await handle.restart()
        await handle.recycle()
    told = written(caplog)
    on = {"kernel": "7"}
    began = {"started": logs.moment(start), "asleep": None}
    never = {"started": None, "seconds": None, "asleep": None}
    over = [fields for name, fields in told if name == "notice.over_budget"]
    assert [(fields["speaker"], fields["over"] > 0) for fields in over] == [("体征", True)]
    assert [(name, fields) for name, fields in told if name != "notice.over_budget"] == [
        ("cell.submitted", {**on, "ticket": "cell-1", "full_output": None, "lines": 2}),
        ("cell.finished", {**on, "ticket": "cell-1", "number": 1, "status": "ok", "seconds": 1.5, **began}),
        ("look.submitted", {**on, "ticket": "look-1", "full_output": None, "lines": 1}),
        ("watch.registered", {**on, "name": "train", "ticket": "cell-1"}),
        ("watch.finished", {**on, "name": "train", "ticket": "cell-1", "status": "ok", "seconds": 2.0, **began}),
        ("watch.registered", {**on, "name": "crawl", "ticket": None}),
        ("kernel.described", {**on, "description": "改跑测试"}),
        # 重启当场把没跑完的记为丢了：一眼从没开始，没有耗时；监视开始时没有时刻（不经过消息），同样没有。
        ("look.finished", {**on, "ticket": "look-1", "status": "lost", **never}),
        ("watch.finished", {**on, "name": "crawl", "ticket": None, "status": "lost", **never}),
        ("kernel.restarted", {**on, "launch": 2}),
        ("kernel.recycled", on),
    ]


@pytest.mark.integration
async def test_a_daemon_writes_a_kernels_life_and_its_own_end(daemon: DaemonFactory, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with daemon() as hosted:
        build = await hosted.kernel()
        with pytest.raises(ValueError):
            await hosted.create("孤儿", parent="9")
        # 一页装不下的输出：画页的那一刻换成提示语，写 page.omitted。
        woke = await loommux.cell(build, "print('x' * 200_000)", done_within=30)
        assert "输出已省略" in repr(woke)
        async with attending(hosted.runtime, "1"):
            pass
        pid = (await build.snapshot())["pid"]
        os.kill(pid, signal.SIGKILL)
        await becomes(build, lambda state: state["status"] == "dead")
    events = written(caplog)

    def first(name: str) -> dict[str, Any]:
        return next(fields for event, fields in events if event == name)

    assert first("kernel.created") == {"kernel": "1", "description": "build", "parent": None, "cwd": str(hosted.cwd.resolve())}
    # 被拒的申请不占号：记下要放进哪一组与为什么，没有号。
    assert [fields for event, fields in events if event == "kernel.create_refused"] == [{"parent": "9", "reason": "no_parent"}]
    assert {key: first("kernel.launched")[key] for key in ("kernel", "launch")} == {"kernel": "1", "launch": 1}
    assert first("page.omitted")["ticket"] == "cell-1" and first("page.omitted")["where"] == "Out[1]"
    assert [event for event, _ in events if event.startswith("presence.")] == ["presence.held", "presence.released"]
    assert first("kernel.died") == {"kernel": "1", "launch": 1, "code": -signal.SIGKILL}
    # 收尾：开着的那一台由监督收掉，守护者说开始与收完。
    assert first("daemon.stopped") == {"kernels": 1}
    assert [event for event, _ in events if event.startswith("daemon.")] == ["daemon.stopping", "daemon.stopped"]
