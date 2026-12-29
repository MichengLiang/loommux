"""一台出错，只淹这一台：kernel 发来的消息逐条防着，读者与看护里没想到的错只结束那一台的这一生。

起真实的守护者与两台 kernel；每一条都核对兄弟照常、守护者的日志里有那一行（loommux#017）。
设计见 :ref:`一台出错，只淹这一台`。
"""

import contextlib
import errno
import gc
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import procfs
import pytest
import zmq
from becoming import becomes, ended
from jupyter_client.asynchronous.client import AsyncKernelClient
from jupyter_client.manager import AsyncKernelManager
from keepers import DaemonFactory
from logbook import written

import loommux
from loommux.contract.sideband import Expectation
from loommux.keeper.life import process, supervision
from loommux.keeper.life.process import KernelProcess
from loommux.platforms.keeper import native

# 使用者代码能往 IOPub 发任何形状的消息：一条没有 text 的 stream，翻译器在 content["text"] 上抛 KeyError。
MALFORMED = (
    'k = get_ipython().kernel\nk.session.send(k.iopub_socket, "stream", {"name": "stdout"}, parent=k.get_parent("shell"))\nprint("sent")'
)


# ipykernel 7.4 的 Kernel.start 先让 control 通道收消息（在它自己的线程里），下一步主线程才第一次取 manager：中间到的子壳申请撞上断言，没有
# 回答。平时这一刻短得多半碰不上，开机文件在 start 之前执行，在这里把它撑到 0.3 秒，申请早没早发就看得出来。
SLOW_TO_BE_READY = """
import threading, time
from ipykernel.shellchannel import ShellChannelThread

_manager = ShellChannelThread.manager


def _slow(self):
    if self._manager is None and threading.current_thread() is self.parent_thread:
        time.sleep(0.3)
    return _manager.fget(self)


ShellChannelThread.manager = property(_slow)
"""


async def _works(handle: Any) -> None:
    assert (await loommux.cell(handle, "print(21 * 2)", done_within=30)).output == "42\n"


async def test_a_message_the_reader_cannot_translate_is_skipped(daemon: DaemonFactory, caplog: pytest.LogCaptureFixture) -> None:
    async with daemon() as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        assert (await loommux.cell(a, MALFORMED, done_within=30)).output == "sent\n"
        # 读这一页的 Agent 由 kernel 里的记录器报“没记全”：它用的是同一份翻译，在同一条消息上出同样的错。
        # 记录线程在那一格之后写库：那一格结束以后才说的在信箱里。
        await becomes(a, lambda state: any("没记全" in word["text"] for word in [*state["notices"], *state["mailbox"]]))
        await _works(a)
        await _works(b)
    assert [(fields["kernel"], fields["channel"], fields["msg_type"]) for _, fields in written(caplog, "reader.skipped")] == [
        ("1", "iopub", "stream")
    ]
    assert written(caplog, "crash") == []


async def test_a_reader_that_breaks_ends_only_its_own_life(
    daemon: DaemonFactory, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = supervision.pump

    async def broken(*_args: object) -> None:
        raise RuntimeError("读者坏了")

    async with daemon() as hosted:
        b = await hosted.kernel("b")
        monkeypatch.setattr(supervision, "pump", broken)
        a = await hosted.client.get(await hosted.create("a"))
        state = await becomes(a, lambda state: state["status"] == "dead")
        assert "守护者读这一生的消息时出错（RuntimeError: 读者坏了）" in state["error"]
        await _works(b)
        # 看护还在：修好以后 restart 起新的一生，照常用。
        monkeypatch.setattr(supervision, "pump", real)
        await a.restart()
        await becomes(a, loommux.is_idle)
        await _works(a)
    crashed = written(caplog, "crash")
    assert [(fields["kernel"], fields["launch"], fields["where"]) for _, fields in crashed] == [
        (a.descriptor.object_id, 1, "读这一生的消息")
    ]


# 估两秒：拉起两次，各半秒，另有撑宽的那两次 0.3 秒。
async def test_what_the_old_life_left_unread_does_not_make_the_new_one_ready(
    daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    startup = tmp_path / "slow_to_be_ready.py"
    startup.write_text(SLOW_TO_BE_READY, encoding="utf-8")
    real = supervision.pump

    async def broken(client: AsyncKernelClient, *_args: object) -> None:
        # 起得慢的一生里，就绪探测问了不止一次 kernel_info：多出来的回答到了，还没有人读，读者就坏了。
        client.kernel_info()
        for channel in (client.shell_channel, client.iopub_channel):
            assert await channel.socket.poll(10_000), "多问的那一次没有回答"
        raise RuntimeError("读者坏了")

    async with daemon(startup=[startup]) as hosted:
        monkeypatch.setattr(supervision, "pump", broken)
        a = await hosted.client.get(await hosted.create("a"))
        await becomes(a, lambda state: state["status"] == "dead")
        monkeypatch.setattr(supervision, "pump", real)
        await a.restart()
        await becomes(a, loommux.is_idle)
        await _works(a)


async def test_a_tending_that_breaks_ends_only_its_own_life(
    daemon: DaemonFactory, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = KernelProcess.execute

    def execute(self: KernelProcess, source: str, expectation: Expectation | None = None) -> str:
        # a 是这个守护者领的第一台：1 号。
        if self._identity == "1":
            raise RuntimeError("发不出去")
        return real(self, source, expectation)

    async with daemon() as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        monkeypatch.setattr(KernelProcess, "execute", execute)
        woke = await loommux.cell(a, "1", done_within=30)
        # 交出去的那一格随这一生没了，等它的人醒来；对象写明是守护者出的错。
        assert woke.state["cell"]["status"] == "lost"
        assert "守护者看护它时出错（RuntimeError: 发不出去）" in (await becomes(a, lambda state: state["status"] == "dead"))["error"]
        await _works(b)
        monkeypatch.setattr(KernelProcess, "execute", real)
        await a.restart()
        await becomes(a, loommux.is_idle)
        await _works(a)
    assert [(fields["kernel"], fields["where"]) for _, fields in written(caplog, "crash")] == [(a.descriptor.object_id, "看护它")]


@pytest.mark.parametrize("times", [1, 2], ids=["once", "every time"])
async def test_a_recycling_that_breaks_takes_nobody_along(
    daemon: DaemonFactory, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, times: int
) -> None:
    """收一台时出错（进程树那种边界靠 psutil 扫全机，它抛过 ``RuntimeError``，loommux#031）：兄弟照常，这一台照样离开目录，再收一遍；还是收不掉，至少不留着
    那个 kernel（loommux#065）。"""

    caplog.set_level(logging.INFO)
    real = process._reap
    broke: list[int] = []

    def reap(*args: Any) -> int | None:
        if len(broke) < times:
            broke.append(1)
            raise RuntimeError("收不掉")
        return real(*args)

    async with daemon() as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        pid = (await a.snapshot()).to_dict()["pid"]
        life = procfs.cgroup(pid)
        monkeypatch.setattr(process, "_reap", reap)
        await a.recycle()
        await ended(a)
        await procfs.until(lambda: len(broke) == times and native.gone(pid))
        await _works(b)
    # 一直收不掉的那一种，守夜人还守着：守护者（这个测试进程）退出时由它收，这里替它收。
    with contextlib.suppress(OSError):
        (life / "cgroup.kill").write_text("1")
    crashed = [(fields["kernel"], fields["where"]) for _, fields in written(caplog, "crash")]
    assert crashed == [("1", "回收它"), ("1", "收掉它")][:times]


def _open_connections() -> list[zmq.Context[Any]]:
    """这个进程里还没关的 zmq Context。直接数：没关的只在被回收时才警告，那时落在别的测试上。"""

    return [found for found in gc.get_objects() if isinstance(found, zmq.Context) and not found.closed]


async def test_a_failed_launch_closes_both_connections_and_a_restart_gets_fresh_ones(
    daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_client: AsyncKernelClient, **_options: Any) -> None:
        raise OSError("通道开不了")

    before = _open_connections()
    async with daemon() as hosted:
        with monkeypatch.context() as patch:
            patch.setattr(AsyncKernelClient, "start_channels", broken)
            handle = await hosted.client.get(await hosted.create())
            failed = await becomes(handle, lambda state: state["status"] == "failed")
        assert "建立通信通道" in failed["error"] and "通道开不了" in failed["error"]
        assert not [left for left in _open_connections() if left not in before]
        await handle.restart()
        restarted = await becomes(handle, lambda state: state["status"] != "restarting")
        assert loommux.is_idle(restarted), restarted["error"]
        await _works(handle)
    assert not [left for left in _open_connections() if left not in before]


async def test_a_kernel_that_cannot_be_taken_down_leaves_no_connection_open(daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """留着不关，它成了垃圾以后，回收它的那个线程会一直堵着（loommux#072）。"""

    def reap(*_args: Any) -> int | None:
        raise RuntimeError("收不掉")

    before = _open_connections()
    async with daemon() as hosted:
        a = await hosted.kernel("a")
        life = procfs.cgroup((await a.snapshot()).to_dict()["pid"])
        monkeypatch.setattr(process, "_reap", reap)
        await a.recycle()
        await ended(a)
    # 守护者退出时由守夜人收的那一份，这里替它收。
    with contextlib.suppress(OSError):
        (life / "cgroup.kill").write_text("1")
    assert [left for left in _open_connections() if left not in before] == []


async def test_a_life_after_one_that_could_not_be_disconnected_is_an_ordinary_one(
    daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """重启时关连接出错，这一生记为没了；再重启照常，新的一生派生的进程回收时照样收掉，不当成已经收过。"""

    async with daemon() as hosted:
        a = await hosted.kernel("a")
        with monkeypatch.context() as patched:
            patched.setattr(AsyncKernelClient, "stop_channels", _breaks_before(AsyncKernelClient.stop_channels))
            await a.restart()
            assert "关不掉" in (await becomes(a, lambda state: state["status"] == "dead"))["error"]
        await a.restart()
        await becomes(a, loommux.is_idle)
        # 自己开会话：只杀 kernel 那个进程组的收不到它，收边界才收得到。
        await loommux.cell(a, "import subprocess\nsubprocess.Popen(['sleep', '7207'], start_new_session=True);", done_within=30)
        assert procfs.marked((7207,))
        await a.recycle()
        await ended(a)
        assert not procfs.marked((7207,))


def _breaks_before(real: Callable[..., Any]) -> Callable[..., Any]:
    def stop_channels(_self: AsyncKernelClient) -> None:
        raise RuntimeError("关不掉")

    return stop_channels


def _breaks_after(real: Callable[..., Any]) -> Callable[..., Any]:
    async def cleanup_resources(self: AsyncKernelManager, restart: bool = False) -> None:
        await real(self, restart=restart)
        raise RuntimeError("关不掉")

    return cleanup_resources


@pytest.mark.parametrize(
    ("taken", "owner", "name", "broken", "crashes"),
    [
        # 关过一次的不再关：再收一遍就过了，不多记一条。
        (True, AsyncKernelClient, "stop_channels", _breaks_before, ["回收它"]),
        (False, AsyncKernelClient, "stop_channels", _breaks_before, ["回收它", "收掉它", "放手"]),
        (False, AsyncKernelManager, "cleanup_resources", _breaks_after, ["回收它", "收掉它", "放手"]),
    ],
    ids=["its process taken, the client", "the client", "the manager"],
)
async def test_a_connection_that_cannot_be_closed_takes_nobody_along(
    daemon: DaemonFactory,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    taken: bool,
    owner: type,
    name: str,
    broken: Callable[[Callable[..., Any]], Callable[..., Any]],
    crashes: list[str],
) -> None:
    """关连接出错，不论进程收掉了没有，都只算在这一台头上；一份出错时别的照样关，最后一份不剩。"""

    def reap(*_args: Any) -> int | None:
        raise RuntimeError("收不掉")

    before = _open_connections()
    async with daemon() as hosted:
        a, b = await hosted.kernel("a"), await hosted.kernel("b")
        life = procfs.cgroup((await a.snapshot()).to_dict()["pid"])
        with monkeypatch.context() as patched:
            if not taken:
                patched.setattr(process, "_reap", reap)
            patched.setattr(owner, name, broken(getattr(owner, name)))
            await a.recycle()
            await ended(a)
            await procfs.until(lambda: len(written(caplog, "crash")) >= len(crashes))
        await _works(b)
    with contextlib.suppress(OSError):
        (life / "cgroup.kill").write_text("1")
    assert [(fields["kernel"], fields["where"]) for _, fields in written(caplog, "crash")] == [("1", where) for where in crashes]
    assert [left for left in _open_connections() if left not in before] == []


async def test_a_kernel_that_gets_no_directory_fails_to_start_and_takes_nobody_along(
    daemon: DaemonFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """盘满的时候申请一台：没能启动的是它，原因写在它身上；腾出地方以后重启就好（loommux#065）。"""

    async with daemon() as hosted:
        b = await hosted.kernel("b")
        real: Callable[..., None] = os.mkdir

        def full(path: str, *_args: Any, **_kwargs: Any) -> None:
            raise OSError(errno.ENOSPC, "No space left on device", path)

        monkeypatch.setattr(os, "mkdir", full)
        a = await hosted.client.get(await hosted.create("a"))
        state = await becomes(a, lambda state: state["status"] == "failed")
        assert "No space left on device" in state["error"]
        await _works(b)
        monkeypatch.setattr(os, "mkdir", real)
        await a.restart()
        await becomes(a, loommux.is_idle)
        await _works(a)
