"""systemd 的 scope（``platforms/systemd_scope/keeper.py``）：守护者一侧的边界自己答应的几样。

认谁是这一生的边界、请里面的停下、数里面还有几个、读它占了多少，与 scope 被 systemd 收走以后各怎样说。多数用 ``tmp_path`` 下一个假的 cgroup 目录，
发信号的那一层换成只记录：这里没有要收的进程（:ref:`会收进程的代码怎样测`）。守护者怎样用它收掉一生，在 ``tests/keeper/life/test_process.py``，读数怎样上看板，在
``tests/keeper/housekeeping/test_readings.py``。

不写 ``own_world``：真的 scope 要连 systemd 用户实例，在自己的用户命名空间里连不上。

见 :ref:`一生一个 cgroup`。
"""

import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from loommux.platforms.systemd_scope import keeper as systemd_scope


def test_a_life_reads_as_its_working_set_and_cpu_time(tmp_path: Path) -> None:
    """工作集是 memory.current 减去 inactive_file；scope 被 systemd 收走（目录不在）时没有读数。"""

    (tmp_path / "memory.current").write_text("954000000\n")
    (tmp_path / "memory.stat").write_text("anon 539000000\nfile 400000000\ninactive_file 400000000\n")
    (tmp_path / "cpu.stat").write_text("usage_usec 1234567\nuser_usec 1000000\nsystem_usec 234567\n")
    assert systemd_scope.Scope(tmp_path).usage() == (554000000, 1234567)
    assert systemd_scope.Scope(tmp_path / "collected.scope").usage() is None


@pytest.mark.parametrize(
    ("read_as", "its_own"),
    [("daemon.scope", False), ("app.slice", False), ("kernel.scope", True)],
    ids=["the-daemons-own-cgroup", "not-a-scope", "another-scope"],
)
def test_the_boundary_is_a_scope_other_than_the_daemons_own(read_as: str, its_own: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """两侧的读数都是假的：``boundary_of`` 只读、只交回一个值，这里没有进程，也没有人写 ``cgroup.kill``。"""

    life, own = Path("/fake") / read_as, Path("/fake/daemon.scope")
    kernel = os.getpid() + 1
    monkeypatch.setattr(systemd_scope, "_cgroup_of", {kernel: life, os.getpid(): own}.__getitem__)
    if its_own:
        assert systemd_scope.boundary_of(kernel) == systemd_scope.Scope(life)
    else:
        with pytest.raises(RuntimeError, match="没有进它自己的 scope"):
            systemd_scope.boundary_of(kernel)


@pytest.mark.parametrize("still_inside", [True, False], ids=["a-member", "moved-away-or-someone-else"])
def test_a_scope_asks_only_those_still_inside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, still_inside: bool) -> None:
    """名单读出来以后，那个号可能已经搬走，或发给了别人：都在别的 cgroup 里，不发。发信号的那一层换成只记录。"""

    asked: list[int] = []
    monkeypatch.setattr(signal, "pidfd_send_signal", lambda _descriptor, number: asked.append(number))
    monkeypatch.setattr(systemd_scope, "_cgroup_of", lambda _pid: tmp_path if still_inside else tmp_path.with_name("elsewhere"))
    # 名单上还有一个读完就退出了的：大过 pid_max 上限（2²²）的号，没有进程会占着它。
    (tmp_path / "cgroup.procs").write_text(f"{(1 << 22) + 1}\n{os.getpid()}\n")
    systemd_scope.Scope(tmp_path).ask(set())
    assert asked == ([signal.SIGTERM] if still_inside else [])


def test_one_that_takes_no_signal_does_not_keep_the_others_from_being_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """以 root 跑着的那一个收不到我们的信号；它自己开的子 cgroup 里的也算里面的。发信号的那一层换成只记录。"""

    nested = tmp_path / "nested"
    nested.mkdir()
    ours, parents = os.getpid(), os.getppid()
    (tmp_path / "cgroup.procs").write_text(f"{ours}\n")
    (nested / "cgroup.procs").write_text(f"{parents}\n")
    monkeypatch.setattr(systemd_scope, "_cgroup_of", {ours: tmp_path, parents: nested}.__getitem__)
    asked: list[int] = []

    def send(_descriptor: int, number: int) -> None:
        asked.append(number)
        if len(asked) == 1:
            raise PermissionError("以 root 跑着")

    monkeypatch.setattr(signal, "pidfd_send_signal", send)
    scope = systemd_scope.Scope(tmp_path)
    assert (scope.remaining(set()), scope.remaining({ours})) == (2, 1)
    scope.ask(set())
    assert asked == [signal.SIGTERM, signal.SIGTERM]
    asked.clear()
    scope.ask({ours, parents})
    assert asked == []


@contextmanager
def _scope() -> Iterator[tuple[systemd_scope.Scope, Callable[[], None]]]:
    """一个真的 scope，里面只有一个睡着的进程；交回它与“收走它”：进程死了，systemd 随后收走目录。"""

    with subprocess.Popen([*systemd_scope.SCOPE, "sleep", "60"]) as sleeper:

        def collect() -> None:
            sleeper.kill()
            sleeper.wait()
            # 在同步的读写中间等 systemd 收走目录，没有可以等的事件。
            _until(lambda: not scope.directory.exists())

        try:
            _until(lambda: systemd_scope.settled(sleeper.pid) is not None)
            scope = systemd_scope.boundary_of(sleeper.pid)
            yield scope, collect
        finally:
            sleeper.kill()


def _until(check: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20
    while not check():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.integration
def test_a_scope_collected_between_opening_and_reading_counts_as_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    """打开以后 scope 才被收走，读与写报的是 ENODEV，不是 FileNotFoundError：都是“已经收走了”。"""

    with _scope() as (scope, collect):

        def read_late(path: Path) -> str:
            with path.open() as file:
                collect()
                return file.read()

        monkeypatch.setattr(Path, "read_text", read_late)
        assert scope.usage() is None
    with _scope() as (scope, collect):

        def write_late(path: Path, text: str) -> None:
            with path.open("w") as file:
                collect()
                file.write(text)

        monkeypatch.undo()
        monkeypatch.setattr(Path, "write_text", write_late)
        scope.reap()


def test_other_failures_of_the_cgroup_files_are_not_taken_for_gone(tmp_path: Path) -> None:
    for file in ("memory.current", "cgroup.kill"):
        (tmp_path / file).mkdir()
    with pytest.raises(IsADirectoryError):
        systemd_scope.Scope(tmp_path).usage()
    with pytest.raises(IsADirectoryError):
        systemd_scope.Scope(tmp_path).reap()
