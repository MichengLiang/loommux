"""在测试进程里托管守护者：Runtime、守护者与本地客户端，以及领一台空闲的 kernel。

夹具交回异步上下文的工厂，测试体里写 ``async with``：守护者的任务组在测试体的作用域里，后台任务出错会当场取消这条测试
（:ref:`共用的夹具`）。层级声明在夹具上：守护者领 kernel 经 ``systemd-run`` 起子进程。
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import doors
import pytest
from hypermorph import ObjectHandle, PythonClient, Runtime
from testguards.tiers import tier

import loommux
from loommux.keeper.daemon_object import Daemon


def nobody_stops() -> None:
    """守护者的停机回调：测试里没有人从守护者这一侧请求停下。"""


@dataclass(frozen=True)
class Hosted:
    """托管着的守护者：它的 Runtime、守护者对象与一个本地客户端；``cwd`` 是领 kernel 时默认的工作目录，``url`` 是先开的门的地址。"""

    runtime: Runtime
    keeper: Daemon
    client: PythonClient
    cwd: Path
    url: str | None = None

    async def kernel(self, description: str = "build", cwd: Path | None = None, parent: str | None = None) -> ObjectHandle[Any]:
        """领一台 kernel，等它空闲，交回句柄；号在句柄上（``handle.descriptor.object_id``），新守护者领的第一台是 ``1``。"""

        identity = (await self.runtime.submit(self.keeper.create, description, str(cwd or self.cwd), parent)).value
        handle = await self.client.get(identity)
        assert (await loommux.wait(handle, loommux.is_idle, timeout=30)).reason == "reached"
        return handle


@asynccontextmanager
async def hosted(cwd: Path, *, door: bool = False, **options: Any) -> AsyncIterator[Hosted]:
    """起一个守护者；``options`` 原样交给 :func:`loommux.daemon`（开机文件、门的地址、MCP 门……）。

    ``door`` 为真时先开门（``create_app``），把门的地址交给守护者：kernel 里的 ``Kernels`` 要连回它。
    """

    async with Runtime() as runtime, AsyncExitStack() as stack:
        url = None
        if door:
            url = options["url"] = await stack.enter_async_context(
                doors.serving(runtime, loommux.create_app(runtime, browser=cwd / "unbuilt"))
            )
        keeper = await stack.enter_async_context(loommux.daemon(runtime, nobody_stops, **options))
        client = await stack.enter_async_context(PythonClient.local(runtime))
        yield Hosted(runtime, keeper, client, cwd, url)


@pytest.fixture
@tier("integration")
def daemon(tmp_path: Path) -> Callable[..., AbstractAsyncContextManager[Hosted]]:
    """起守护者的工厂：``async with daemon(**选项) as hosted``；领的 kernel 默认在这条测试的 ``tmp_path`` 里。"""

    return partial(hosted, tmp_path)


@pytest.fixture
@tier("integration")
def idle_kernel(
    daemon: Callable[..., AbstractAsyncContextManager[Hosted]],
) -> Callable[..., AbstractAsyncContextManager[ObjectHandle[Any]]]:
    """守护者加一台空闲的 kernel（号 ``1``，描述 ``build``）：``async with idle_kernel(**选项) as build``。"""

    @asynccontextmanager
    async def build(**options: Any) -> AsyncIterator[ObjectHandle[Any]]:
        async with daemon(**options) as hosted:
            yield await hosted.kernel()

    return build
