"""在场簿（:ref:`在场：有人一直踩，就别收`）：结束了的 kernel 的声明随之删去，新申请的号从没声明开始。

点一下、按住与看板、回收器怎样用它，在 tests/test_recycling.py。

证明的规格：:ref:`对象 presence`。
"""

from collections.abc import Callable
from functools import partial
from typing import Any

import anyio
from hypermorph import ObjectHandle, PythonClient, Runtime

from loommux.contract.names import PRESENCE_ID
from loommux.door.attendance import attending, until_gone
from loommux.keeper.application import _is_kernel
from loommux.keeper.kernel import Kernel
from loommux.keeper.presence import Arrived, Left, Presence


async def until(handle: ObjectHandle[Any], predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """等到在场簿的 kernels 合 predicate，交回它。"""

    with anyio.fail_after(5):
        async with handle.observe() as states:
            async for state in states:
                if predicate(dict(state["kernels"])):
                    return dict(state["kernels"])
    raise AssertionError("在场簿结束了")


async def test_a_declaration_ends_with_its_kernel_and_a_new_number_starts_undeclared() -> None:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        presence = objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
        runtime.attach(runtime.directory(), into=presence._directory)
        book = await client.get(PRESENCE_ID)
        objects.open("1", Kernel(identity="1", cwd="/work", description="测试"))
        # 刚打开的 kernel 马上认得：不等目录传到在场簿。
        await book.heartbeat("1")
        runtime.send(PRESENCE_ID, Arrived("1", "old"))
        await until(book, lambda kernels: kernels.get("1", {}).get("attendees") == 1)

        await objects.close("1")
        await until(book, lambda kernels: "1" not in kernels)

        objects.open("2", Kernel(identity="2", cwd="/work", description="测试"))
        # 回收了的那一台的连接迟到的“走了”不留下什么；新的号从没声明过。消息按投递的顺序交，所以“走了”在“来了”之前办完。
        runtime.send(PRESENCE_ID, Left("1", "old"))
        runtime.send(PRESENCE_ID, Arrived("2", "new"))
        kernels = await until(book, lambda kernels: "2" in kernels)
        assert kernels == {"2": kernels["2"]}
        assert kernels["2"]["attendees"] == 1


async def test_attending_lets_go_however_the_stretch_ends_and_until_gone_says_why() -> None:
    # 按住的人各有各的传输：attend 的连接断开、MCP 门的流合上或换默认都是取消；“走了”在每一种结束里都投
    # （loommux/door/attendance.py）。
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        presence = objects.open(PRESENCE_ID, Presence(is_kernel=partial(_is_kernel, objects)))
        runtime.attach(runtime.directory(), into=presence._directory)
        book = await client.get(PRESENCE_ID)
        objects.open("7", Kernel(identity="7", cwd="/work", description="测试"))

        async with attending(runtime, "7"):
            await until(book, lambda kernels: kernels.get("7", {}).get("attendees") == 1)
        await until(book, lambda kernels: kernels["7"]["attendees"] == 0)

        with anyio.CancelScope() as scope:
            async with attending(runtime, "7"):
                await until(book, lambda kernels: kernels["7"]["attendees"] == 1)
                scope.cancel()
                await anyio.sleep_forever()
        await until(book, lambda kernels: kernels["7"]["attendees"] == 0)

        async with anyio.create_task_group() as tasks:
            reasons: list[str] = []

            async def hold() -> None:
                async with attending(runtime, "7"):
                    reasons.append(await until_gone(runtime, "7"))

            tasks.start_soon(hold)
            await until(book, lambda kernels: kernels["7"]["attendees"] == 1)
            await objects.close("7")
        assert reasons == ["kernel 7 不在了，按住随之结束"]
        await until(book, lambda kernels: "7" not in kernels)
