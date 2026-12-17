"""macOS 上守护者一侧：设施的译本与进程树的边界，在 macOS 上真跑。

设施在 ``platforms/macos/keeper.py``，边界在 ``platforms/process_tree/keeper.py``。
配置在旁边的 ``pytest.ini``（只在 macOS 上点名跑）。见 :ref:`macOS 的译本`。
"""

import os
import select
import signal
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from processes import SPAWN, SPAWNED, exited_pid, leave_nothing, marked, until

from loommux.platforms.macos import keeper
from loommux.platforms.process_tree import keeper as process_tree

# “kernel”在新会话里拉起（jupyter_client 在 POSIX 上就这样拉起），派生带记号的进程，然后一直活着。
_KERNEL = f"""
import subprocess, sys, time
first = 1
{SPAWN}
time.sleep(120)
"""

# 烧 0.5 秒 CPU，然后等标准输入关上才退出：测试读得到它活着时的用量，再让它退出。
_BURN = """
import sys, time
end = time.process_time() + 0.5
while time.process_time() < end:
    pass
sys.stdin.read()
"""

# “kernel”拉起烧 CPU 的那一个，读到一行就让它退出，报一声，然后一直活着。
_HOLD = """
import subprocess, sys
burner = subprocess.Popen([sys.executable, '-c', sys.argv[1]], stdin=subprocess.PIPE)
sys.stdin.readline()
burner.stdin.close()
burner.wait()
print('exited', flush=True)
sys.stdin.read()
"""


def test_the_exit_descriptor_turns_readable_when_the_process_exits_and_leaves_it_unreaped() -> None:
    child = subprocess.Popen(["sleep", "30"])
    descriptor = keeper.exit_descriptor(child.pid)
    try:
        assert select.select([descriptor], [], [], 0)[0] == []
        child.kill()
        assert select.select([descriptor], [], [], 10)[0] == [descriptor]
        # 只看不收：退出码仍归拉起它的一方。
        assert keeper.gone(child.pid)
        assert child.wait(timeout=10) == -signal.SIGKILL
    finally:
        os.close(descriptor)
        child.kill()
        child.wait()


def test_the_exit_descriptor_of_a_process_already_gone_is_readable_at_once() -> None:
    descriptor = keeper.exit_descriptor(exited_pid())
    try:
        assert select.select([descriptor], [], [], 0)[0] == [descriptor]
    finally:
        os.close(descriptor)


def test_the_boundary_takes_the_group_and_the_tree_escaped_by_new_sessions() -> None:
    marks = ("7511", "7512", "7513")
    kernel = subprocess.Popen([sys.executable, "-c", _KERNEL, *marks], start_new_session=True)
    try:
        until(lambda: len(marked(marks)) == SPAWNED)
        boundary = process_tree.settled(kernel.pid)
        assert boundary is not None
        boundary.reap()
        assert kernel.wait(timeout=10) == -signal.SIGKILL
        until(lambda: not marked(marks))
        assert boundary.usage() is None
    finally:
        leave_nothing(marks, kernel)


def test_a_process_that_does_not_lead_its_own_group_is_not_a_boundary() -> None:
    child = subprocess.Popen(["sleep", "30"])
    try:
        with pytest.raises(RuntimeError):
            process_tree.boundary_of(child.pid)
        assert process_tree.settled(child.pid) is None
    finally:
        child.kill()
        child.wait()


def test_the_cpu_of_members_that_have_exited_stays_in_the_usage() -> None:
    kernel = subprocess.Popen(
        [sys.executable, "-c", _HOLD, _BURN], start_new_session=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert kernel.stdin is not None and kernel.stdout is not None
    try:
        boundary = process_tree.boundary_of(kernel.pid)
        readings: list[tuple[int, int]] = []

        def burnt() -> bool:
            usage = boundary.usage()
            assert usage is not None
            readings.append(usage)
            return usage[1] >= 500_000

        until(burnt)
        kernel.stdin.write("\n")
        kernel.stdin.flush()
        assert kernel.stdout.readline() == "exited\n"
        after = boundary.usage()
        assert after is not None
        resident, cpu = after
        assert resident > 0
        # 退出的成员最后一次读到的用量留在累计里：不然少了它那 0.5 秒，看板两轮之差是负数。
        assert cpu >= readings[-1][1]
    finally:
        kernel.kill()
        kernel.wait()


def test_client_at_names_the_process_behind_a_connection() -> None:
    connect = "import socket, sys; s = socket.create_connection(('127.0.0.1', int(sys.argv[1]))); sys.stdin.read()"
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(10)
        child = subprocess.Popen([sys.executable, "-S", "-c", connect, str(server.getsockname()[1])], stdin=subprocess.PIPE)
        try:
            connection, client = server.accept()
            with connection:
                assert keeper.client_at(client, server.getsockname()[1]) == child.pid
        finally:
            child.kill()
            child.wait()


def test_cwd_reads_where_the_process_is(tmp_path: Path) -> None:
    child = subprocess.Popen(["sleep", "30"], cwd=tmp_path)
    try:
        until(lambda: keeper.cwd(child.pid) == os.path.realpath(tmp_path))
    finally:
        child.kill()
        child.wait()
    assert keeper.cwd(child.pid) is None
