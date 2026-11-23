"""内核里的监视登记处。

监视（watch）是一个有名字的 awaitable：主壳的格子登记它，它作为内核事件循环上的任务运行，
格子登记完就结束，等待发生在网关。本模块作为 IPython 扩展加载
（``--ext kernel_wait.kernelside``），加载后用户命名空间里有登记处 ``watches``::

    watches.start("pipeline", pipeline.run())        # 活儿本身可以是监视
    watches.start("ready", pipeline.ready.wait())    # 一个条件也可以是监视
    watches["ready"].cancel()

监视打印、展示和返回的内容以监视自己的父消息头发布，网关据此把它们归到监视名下；
登记与结束各用一条 ``PROTOCOL_MIME`` 类型的展示消息告知网关。
"""

from __future__ import annotations

import asyncio
import inspect
import math
import traceback
import uuid
from collections.abc import Awaitable, Iterator
from typing import Any, Literal

import anyio
from IPython.display import display

PROTOCOL_MIME = "application/vnd.kernel-wait+json"

type WatchStatus = Literal["running", "ok", "error", "cancelled"]


def _announce(**payload: Any) -> None:
    # 用展示消息而不用 Comm：Comm 消息的父消息头取自内核记录的"创建该任务的格子"，
    # set_thread_parent 改不到它（ipykernel 7.4.0 实测），展示消息则跟随当前上下文。
    display({PROTOCOL_MIME: payload}, raw=True)


class Watch:
    """一个已登记的监视。``status`` 与 ``result`` 在它结束时写入。"""

    def __init__(self, name: str, awaitable: Awaitable[Any]) -> None:
        self.name = name
        self.msg_id = f"watch-{uuid.uuid4().hex}"
        self.status: WatchStatus = "running"
        self.result: Any = None
        self._awaitable = awaitable
        self._scope = anyio.CancelScope()

    def cancel(self) -> None:
        """取消这个监视；它以 ``cancelled`` 结束，等它的人随即醒来。"""
        self._scope.cancel()

    def __repr__(self) -> str:
        return f"<Watch {self.name!r} {self.status}>"


class Watches:
    """登记处：名字到监视的映射，加上运行它们的任务组。"""

    def __init__(self, shell: Any) -> None:
        self._shell = shell
        self._by_name: dict[str, Watch] = {}
        self._send, self._receive = anyio.create_memory_object_stream[Watch](math.inf)
        self._root: asyncio.Task[None] | None = None

    def start(self, name: str, awaitable: Awaitable[Any]) -> Watch:
        """登记并启动一个监视，立即返回。在主壳的格子里调用。

        名字在监视运行期间唯一；结束以后同名可以再登记，新的取代旧的。
        """
        current = self._by_name.get(name)
        if current is not None and current.status == "running":
            if inspect.iscoroutine(awaitable):
                awaitable.close()  # 不会再有人等它；不关掉，解释器会报"协程从未被等待"
            raise ValueError(f"监视 {name!r} 还在运行：先取消它，或者换一个名字")
        watch = Watch(name, awaitable)
        self._by_name[name] = watch
        _announce(event="registered", name=name, msg_id=watch.msg_id)
        if self._root is None:
            # anyio 的任务组只能在任务里进入，而 ipykernel 的事件循环早已在运行，
            # 所以根任务直接挂到这个循环上；它以内的一切都是 anyio。
            self._root = asyncio.get_running_loop().create_task(self._serve(), name="kernel-wait watches")
        self._send.send_nowait(watch)
        return watch

    async def _serve(self) -> None:
        async with anyio.create_task_group() as tasks, self._receive:
            async for watch in self._receive:
                tasks.start_soon(self._run, watch, name=f"watch {watch.name}")

    async def _run(self, watch: Watch) -> None:
        parent = self._shell.kernel.session.msg("kernel_wait_watch", {})
        parent["header"]["msg_id"] = watch.msg_id
        # 只改本任务上下文里的父消息头：set_parent 还会改全局回落值，
        # 没有自己父消息头的线程的输出会被一起带到监视名下。
        tokens = self._shell.set_thread_parent(parent)
        error: str | None = None
        try:
            with watch._scope:
                try:
                    watch.result = await watch._awaitable
                    watch.status = "ok"
                    if watch.result is not None:
                        display(watch.result)
                except Exception as exception:
                    watch.status = "error"
                    error = f"{type(exception).__name__}: {exception}"
                    traceback.print_exc()
            if watch._scope.cancelled_caught:
                watch.status = "cancelled"
            _announce(event="done", name=watch.name, status=watch.status, error=error)
        finally:
            self._shell.reset_thread_parent(tokens)

    def __getitem__(self, name: str) -> Watch:
        return self._by_name[name]

    def __iter__(self) -> Iterator[Watch]:
        return iter(self._by_name.values())

    def __repr__(self) -> str:
        return "Watches(" + ", ".join(f"{watch.name}={watch.status}" for watch in self) + ")"


def load_ipython_extension(shell: Any) -> None:
    shell.push({"watches": Watches(shell)})
