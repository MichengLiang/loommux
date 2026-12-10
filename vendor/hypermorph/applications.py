"""应用：接收宿主的 Runtime、装配对象与来源的异步上下文，以及宿主怎样持有它。

# 宿主持有应用

应用接收宿主的 Runtime，打开对象、接上来源或建立外部会话，以 ``yield`` 交出值。它自己的任务组、
客户端会话这类作用域必须由同一个任务进入和退出，所以宿主为它起一个子任务，进入、等待关闭与退出
都在那里完成：IPython 里是 :class:`~hypermorph.Workbench`，服务进程里是
:class:`~hypermorph.http.server.RuntimeServer`。

两个宿主用同一个顺序：Runtime 进入以后进入应用；停止时先退出应用，再结束 Runtime。应用退出时
Runtime 与观察还开着，它可以提交自己的最后状态、结束自己打开的对象，观察者在连接结束之前看得到。
ASGI 的 lifespan 给不了这个顺序：它的退出在网络排空之后，那时 Runtime 已经结束。
停止时应用还在进入（例如等着一个不回话的外部服务），两个宿主都取消它的进入，应用里被屏蔽的清理照常完成；
不取消的话，宿主要等一个可能永远不来的 ``yield``，停止就停不下来。

应用打开的对象由它自己结束：工作台里局部关闭一个应用时宿主还活着，留下的对象会继续运行，同一个
应用也进不来第二次。一个应用的样子是这样::

    @asynccontextmanager
    async def clocked_desk(runtime: Runtime, request_stop: Callable[[], None]) -> AsyncIterator[QueueDesk]:
        async with runtime.object_group() as objects, anyio.create_task_group() as tasks:
            desk = objects.open("desk", QueueDesk())
            runtime.attach(ticks(2.0), into=desk._on_tick)
            tasks.start_soon(follow, runtime, desk)
            try:
                yield desk
            finally:
                tasks.cancel_scope.cancel()

对象组在外、任务组在内：应用自己的循环用着这些对象，要先于对象结束；循环在退出时显式取消，否则
任务组一直等它。挂在对象上的来源随对象结束，不必另外管（:ref:`对象由打开它的块结束`）。

## 有意退场

按需存在的服务在没人用的时候自己走（木棉琴房留守期满，:ref:`有人用时才在的楼：木棉琴房与用户级守护进程的设计`）。走要与 Ctrl+C 走同一条路：
先收尾，再退出应用，再结束 Runtime，观察者在连接结束前看到最终状态；所以说“我走了”的时候应用还得活着，
它不能先结束自己，只能请持有它的一方照自己关它的那条路关它。宿主因此把第二个参数 ``request_stop`` 交给
每个应用：同步、幂等、不等待——请求从应用自己的任务组里发出，等它退出就是等自己。调用以后应用照常活着，
``yield`` 仍挂在宿主那里，直到宿主来关；重复调用、宿主已经在关它时调用、退出以后调用，都什么也不做。
“走”是什么意思由持有者定：服务进程里是停止整项服务，工作台里只放这一个应用，直接进入应用的人（测试、
本地旅程、组合应用进入里层应用）自己交一个，组合应用把收到的那个往下传。不退场的应用不用它。

能力显式交给应用，不经上下文变量（:ref:`Hypermorph 的设计原则与推导方向::思想来路与本文所取` 的 Asphalt 一节），也不按签名嗅探：每个应用的
签名都写着它，类型检查在宿主的调用处就拦得下没写的应用。

应用在运行期间、没有人要它关时自己结束（失败，或者没有失败地返回）怎样处置，由宿主决定：工作台里
可以同时住着几个应用，一个应用结束只结束它自己，失败当场写下、由关闭它的人领取；服务进程只有这一个
应用，它不在了，开着的网络也就没有意义，宿主随之停止。持有机制只在那一刻把结果交给宿主给出的
``on_ended``。请求过停止的应用之后没有失败地结束，是它说过的那件事，不交给 ``on_ended``；失败照旧交。

## 客户端一侧的应用

参与者那一侧也有要跨单元格活着的工作：按管理处的规矩隔一会儿报一声、替人照料一间作为服务运行的温室
（:ref:`参与者同构：谁在按按钮`）。它连着别处的服务，手里只有一个客户端，没有 Runtime。``ClientApplication``
与应用同形，只是第一个参数是宿主手里的那个 :class:`~hypermorph.clients.PythonClient`：连到服务的
:class:`~hypermorph.WorkbenchConnection` 以同一套持有机制托管它（``enter``），关闭连接时先退出它、再退出
客户端，它退出时最后的命令照样送得出去。
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

import anyio

from hypermorph.failures import Failure
from hypermorph.runtime import Runtime

if TYPE_CHECKING:
    from hypermorph.clients import PythonClient

type Application[T] = Callable[[Runtime, Callable[[], None]], AbstractAsyncContextManager[T]]
"""接收宿主的 Runtime 与 ``request_stop``、返回异步上下文管理器的可调用对象，例如
``contextlib.asynccontextmanager`` 装饰的函数或绑定了配置的 ``partial``；上下文交出的值留给持有它的一方。
``request_stop`` 请持有者照自己关它的那条路关掉这个应用（见 :ref:`宿主持有应用` 的“有意退场”）。"""

type ClientApplication[T] = Callable[[PythonClient, Callable[[], None]], AbstractAsyncContextManager[T]]
"""客户端一侧的应用：接收宿主手里的客户端与 ``request_stop``，其余与 :data:`Application` 相同；
由 :meth:`hypermorph.WorkbenchConnection.enter` 托管（见 :ref:`宿主持有应用` 的“客户端一侧的应用”）。"""

# 持有机制不看第一个参数是什么：宿主给它什么，它就交给应用什么（Runtime 或客户端）。
type _Hostable[T] = Callable[[Any, Callable[[], None]], AbstractAsyncContextManager[T]]


def application_name(application: _Hostable[object]) -> str:
    """模块加限定名，``partial`` 取里面的函数；宿主写日志时用它说出是哪个应用。"""

    target = application.func if isinstance(application, partial) else application
    return f"{getattr(target, '__module__', '?')}.{getattr(target, '__qualname__', repr(target))}"


@dataclass(eq=False)
class HostedApplication[T]:
    """宿主任务组里持有一个应用上下文的记录；进入、等待关闭与退出在同一个子任务里。"""

    application: _Hostable[T]
    # 运行期间、没人要它关时应用自己结束：失败时是原因，没有失败地返回时是 None。
    on_ended: Callable[[BaseException | None], None] | None = None
    # 应用请求停止时，宿主照自己关它的那条路去做：服务进程停止整项服务，工作台只关这一个。
    on_stop_requested: Callable[[], None] | None = None
    started: anyio.Event = field(default_factory=anyio.Event)
    stop: anyio.Event = field(default_factory=anyio.Event)
    done: anyio.Event = field(default_factory=anyio.Event)
    value: T | None = None
    entered: bool = False
    stop_requested: bool = False
    # 宿主要它关（close）。工作台的退场直接设 stop，那不是宿主要它关，所以“宿主要它关”不看 stop。
    closing: bool = False
    failure: Failure | None = None
    _scope: anyio.CancelScope | None = None
    # 取消可能早于子任务进入作用域，先记下，进入时投递。
    _cancel_requested: bool = False

    async def run(self, resource: object) -> None:
        """进入、持有并退出应用；``resource`` 是宿主交给应用的第一个参数（Runtime 或客户端）。"""

        try:
            with anyio.CancelScope() as self._scope:
                if self._cancel_requested:
                    self._scope.cancel()
                async with self.application(resource, self.request_stop) as value:
                    self.value, self.entered = value, True
                    self.started.set()
                    await self.stop.wait()
        except anyio.get_cancelled_exc_class():
            raise
        except (Exception, BaseExceptionGroup) as error:
            # 应用失败只结束它自己：宿主任务组若收到异常，会连同 Runtime 与其他应用一起取消。
            # 失败留到关闭这个应用的人领取。
            self.failure = Failure.of(error)
            self._ended(error)
        else:
            self._ended(None)
        finally:
            self.started.set()
            self.done.set()

    def _ended(self, error: BaseException | None) -> None:
        # 进入时与关闭时的结果已有接收者（进入者与关闭者；工作台里进入者走开时，由宿主替它接手，见 workbench/host.py
        # 的 enter）；只有运行期间、没人要它关时的结束交给宿主当场处置。
        if not self.entered or self.closing or self.on_ended is None:
            return
        if error is None and self.stop_requested:
            return
        self.on_ended(error)

    def request_stop(self) -> None:
        """应用说“我走了”：请持有者照自己关它的那条路关掉这个应用；同步、幂等，从不算作再次请求。"""

        if self.stop_requested or self.closing or self.done.is_set():
            return
        self.stop_requested = True
        if self.on_stop_requested is not None:
            self.on_stop_requested()

    def cancel(self) -> None:
        """取消应用的进入或退出；应用里被屏蔽的清理照常完成。"""

        self._cancel_requested = True
        if self._scope is not None:
            self._scope.cancel()

    async def close(self) -> None:
        self.closing = True
        self.stop.set()
        await self.done.wait()
        if self.failure is not None:
            self.failure.deliver()


__all__ = ["Application", "ClientApplication", "HostedApplication", "application_name"]
