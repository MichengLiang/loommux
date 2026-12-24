"""在场簿（:ref:`在场：有人一直踩，就别收`）：结束了的 kernel 的声明随之删去，新申请的号从没声明开始。

点一下、按住与看板、回收器怎样用它，在 ``test_recycling.py``；门怎样替人按住，在 ``tests/door/test_attendance.py``。

证明的规格：:ref:`对象 presence`。
"""

import os
import socket
import subprocess
import sys
from functools import partial

import anyio
import pytest
from becoming import kernels_become
from hypermorph import PythonClient, Runtime

from loommux.contract.names import PRESENCE_ID
from loommux.keeper.application import _is_kernel
from loommux.keeper.housekeeping.hosts import host_at
from loommux.keeper.housekeeping.presence import Arrived, Left, Presence
from loommux.keeper.kernel_object.kernel import Kernel


async def test_a_declaration_ends_with_its_kernel_and_a_new_number_starts_undeclared() -> None:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        presence = objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
        runtime.attach(runtime.directory(), into=presence._directory)
        book = await client.get(PRESENCE_ID)
        objects.open("1", Kernel(identity="1", cwd="/work", description="测试"))
        # 刚打开的 kernel 马上认得：不等目录传到在场簿。
        await book.heartbeat("1")
        runtime.send(PRESENCE_ID, Arrived("1", "old"))
        await kernels_become(book, lambda kernels: kernels.get("1", {}).get("attendees") == 1)

        await objects.close("1")
        await kernels_become(book, lambda kernels: "1" not in kernels)

        objects.open("2", Kernel(identity="2", cwd="/work", description="测试"))
        # 回收了的那一台的连接迟到的“走了”不留下什么；新的号从没声明过。消息按投递的顺序交，所以“走了”在“来了”之前办完。
        runtime.send(PRESENCE_ID, Left("1", "old"))
        runtime.send(PRESENCE_ID, Arrived("2", "new"))
        kernels = await kernels_become(book, lambda kernels: "2" in kernels)
        assert kernels == {"2": kernels["2"]}
        assert kernels["2"]["attendees"] == 1


async def test_the_hosts_are_those_holding_right_now() -> None:
    # 认不出宿主的也算按住，只是不说是谁；同一个进程的几处按住只记一次，最后一处松开它才不在。
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
        book = await client.get(PRESENCE_ID)
        objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))
        for token, host in (("a", 900), ("b", 900), ("c", 100), ("d", None)):
            runtime.send(PRESENCE_ID, Arrived("7", token, host))
        assert (await kernels_become(book, lambda kernels: kernels.get("7", {}).get("attendees") == 4))["7"]["hosts"] == [100, 900]
        runtime.send(PRESENCE_ID, Left("7", "a"))
        runtime.send(PRESENCE_ID, Left("7", "c"))
        assert (await kernels_become(book, lambda kernels: kernels["7"]["attendees"] == 2))["7"]["hosts"] == [900]
        runtime.send(PRESENCE_ID, Left("7", "b"))
        assert (await kernels_become(book, lambda kernels: kernels["7"]["attendees"] == 1))["7"]["hosts"] == []


@pytest.mark.integration
async def test_the_host_is_the_process_at_the_other_end_of_the_connection() -> None:
    connect = "import socket, sys; s = socket.create_connection(('127.0.0.1', int(sys.argv[1]))); sys.stdin.read()"
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(10)
        command = [sys.executable, "-S", "-c", connect, str(server.getsockname()[1])]
        async with await anyio.open_process(command, stdin=subprocess.PIPE) as child:
            connection, peer = await anyio.to_thread.run_sync(server.accept)
            with connection:
                assert await host_at(peer, server.getsockname()) == child.pid
            # 标准输入合上，它读到末尾就退出。
        # 没有对端地址（不是经 TCP 来的），或那个地址不在本机：认不出，不猜。
        assert await host_at(None, server.getsockname()) is None
        assert await host_at(peer, None) is None
        assert await host_at(("192.0.2.1", peer[1]), server.getsockname()) is None


@pytest.mark.integration
async def test_a_connection_just_closed_from_the_same_port_does_not_hide_the_host() -> None:
    # 同一个本地端口先连过别处：那一条关掉以后在 TIME_WAIT 里没有主人，不能拿它当答案。
    def connect(server: socket.socket, port: int = 0) -> socket.socket:
        client = socket.socket()
        client.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        client.bind(("127.0.0.1", port))
        client.connect(server.getsockname())
        return client

    with socket.create_server(("127.0.0.1", 0)) as proxy, socket.create_server(("127.0.0.1", 0)) as door:
        earlier = connect(proxy)
        port = earlier.getsockname()[1]
        accepted, _ = proxy.accept()
        # 先关的一头进 TIME_WAIT。
        earlier.close()
        accepted.close()
        with connect(door, port):
            connection, peer = door.accept()
            with connection:
                assert peer[1] == port and await host_at(peer, door.getsockname()) == os.getpid()
