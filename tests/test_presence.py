"""在场簿（:ref:`在场：有人一直踩，就别收`）：结束了的那一生的声明随之删去，同名再开的新一生不继承旧的。

点一下、按住与看板、回收器怎样用它，在 tests/test_recycling.py。

证明的规格：:ref:`对象 presence`。
"""

from collections.abc import Callable
from functools import partial
from typing import Any

import anyio
from hypermorph import ObjectHandle, PythonClient, Runtime

from kernel_wait.contract.names import PRESENCE_ID
from kernel_wait.door.attendance import attending, until_gone
from kernel_wait.keeper.application import _kernel_life
from kernel_wait.keeper.kernel import Kernel
from kernel_wait.keeper.presence import Arrived, Left, Presence


async def until(handle: ObjectHandle[Any], predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """等到在场簿的 kernels 合 predicate，交回它。"""

    with anyio.fail_after(5):
        async with handle.observe() as states:
            async for state in states:
                if predicate(dict(state["kernels"])):
                    return dict(state["kernels"])
    raise AssertionError("在场簿结束了")


async def test_a_declaration_ends_with_its_life_and_a_new_life_starts_undeclared() -> None:
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        presence = objects.open(PRESENCE_ID, Presence(life_of=partial(_kernel_life, runtime, objects)))
        runtime.attach(runtime.directory(), into=presence._directory)
        book = await client.get(PRESENCE_ID)
        objects.open("a", Kernel(name="a", cwd="/work"))
        # 刚打开的 kernel 马上认得：不等目录传到在场簿。
        await book.heartbeat("a")
        runtime.send(PRESENCE_ID, Arrived("a", "old"))
        await until(book, lambda kernels: kernels.get("a", {}).get("attendees") == 1)

        await objects.close("a")
        await until(book, lambda kernels: "a" not in kernels)

        objects.open("a", Kernel(name="a", cwd="/work"))
        # 旧一生的连接迟到的“走了”落不到新的一生上；新的一生从没声明过。消息按投递的顺序交，所以“走了”在“来了”之前办完。
        runtime.send(PRESENCE_ID, Left("a", "old"))
        runtime.send(PRESENCE_ID, Arrived("a", "new"))
        kernels = await until(book, lambda kernels: "a" in kernels)
        assert kernels["a"]["attendees"] == 1


async def test_attending_lets_go_however_the_stretch_ends_and_until_gone_says_why() -> None:
    # 按住的人各有各的传输：attend 的连接断开、MCP 门的流合上或换默认都是取消；“走了”在每一种结束里都投
    # （kernel_wait/door/attendance.py）。
    async with Runtime() as runtime, runtime.object_group() as objects, PythonClient.local(runtime) as client:
        presence = objects.open(PRESENCE_ID, Presence(life_of=partial(_kernel_life, runtime, objects)))
        runtime.attach(runtime.directory(), into=presence._directory)
        book = await client.get(PRESENCE_ID)
        objects.open("a", Kernel(name="a", cwd="/work"))

        async with attending(runtime, "a"):
            await until(book, lambda kernels: kernels.get("a", {}).get("attendees") == 1)
        await until(book, lambda kernels: kernels["a"]["attendees"] == 0)

        with anyio.CancelScope() as scope:
            async with attending(runtime, "a"):
                await until(book, lambda kernels: kernels["a"]["attendees"] == 1)
                scope.cancel()
                await anyio.sleep_forever()
        await until(book, lambda kernels: kernels["a"]["attendees"] == 0)

        async with anyio.create_task_group() as tasks:
            reasons: list[str] = []

            async def hold() -> None:
                async with attending(runtime, "a"):
                    reasons.append(await until_gone(runtime, "a"))

            tasks.start_soon(hold)
            await until(book, lambda kernels: kernels["a"]["attendees"] == 1)
            await objects.close("a")
        assert reasons == ["kernel a 不在了，按住随之结束"]
        await until(book, lambda kernels: "a" not in kernels)
