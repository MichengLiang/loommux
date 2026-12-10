"""跨进程的看：观察另一个 Runtime 里的对象，像 ``Runtime.views`` 一样只在投影变化时交付。

一座楼里的线只在对象结束时结束（:ref:`Snapshot 与 StateUpdate 的观察语义`）；跨进程的线会因为网络
中断而断，断了是常态而不是结束。:func:`remote_views` 因此自己不以错误结束：
连接失败、观察中断或远端对象结束时交付一次 ``None``，按退避间隔重连，重连后交付
远端当时的基线——即使它与断线前的值相同，消费者在中间收到过 ``None``，需要
把值拿回来。失联期间的每次重试不再交付也不再记日志：什么也没变。

投影函数自己抛出的错误不在此列：那是程序错误，迭代器以它结束，应用领取
:class:`~hypermorph.runtime.SourceTask` 的结果时看到它。把它也当作失联重试，
会无限循环地刷同一条日志。

远端对象的身份与地址是调用方的配置：``connect`` 每次重连调用一次，同一进程里
是 ``PythonClient.local``，两个进程之间是 ``PythonClient.remote``。

目录里的对象一生可以作为 ``life`` 传入：来源只观察这一生，替换或正常结束时交付 ``None`` 并结束，
不把同名新实例的状态接到旧身份上。首帧观察建立后再核对一次描述：只在建立前检查会留下
“检查通过、对象重开、观察拿到新实例”的空档。一生不能倒退，建立后的检查符合预期时，
已经取得的基线才确实属于预期的实例。未限定一生时，来源继续按对象身份跨重开跟随。

投影收到什么形状，取决于用哪种句柄看（见 :ref:`值的形状`）：省略 ``as_type`` 时
是动态句柄，跨进程只拿到线上形状（dataclass 成了 dict，元组成了列表）；给出应用生成的
具体句柄，投影收到领域值，与 :meth:`hypermorph.runtime.Runtime.views` 相同，同一个投影
因此可以在“一座楼里的看”与“跨进程的看”之间搬用。

它是异步上下文管理器，不是异步生成器：连接与观察住在上下文自己的任务里，交出的
迭代器只从一条内存流取值，不持有任何取消作用域。一个在远端连接的作用域里挂起的
异步生成器，被 Runtime 在屏蔽作用域里关掉时，会在另一个嵌套层次退出客户端的任务
组——Trio 以“取消作用域栈被破坏”拒绝，asyncio 不检查但同样不对。上下文退出时
取消连接任务。上下文本身可以直接交给 :meth:`hypermorph.runtime.Runtime.attach`：
消费任务进入它、迭代它、再退出它，连接随这条来源结束——接收方对象结束、来源被取消
或 Runtime 关闭时都是如此（:ref:`交出迭代器的上下文也是来源`）。
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, overload

import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream

from hypermorph.commands import ObjectId
from hypermorph.objects.descriptors import ObjectLife
from hypermorph.runtime import ObjectNotFoundError

from .client import PythonClient
from .handle import ObjectHandle

logger = logging.getLogger(__name__)

# 重连的退避：第一次很快，之后翻倍，到上限为止。
DEFAULT_RETRY: tuple[float, float] = (0.05, 2.0)


@overload
def remote_views[T](
    connect: Callable[[], PythonClient],
    object_id: ObjectId,
    project: Callable[[Mapping[str, Any]], T],
    *,
    as_type: None = None,
    retry: tuple[float, float] | None = None,
    life: ObjectLife | None = None,
) -> contextlib.AbstractAsyncContextManager[AsyncIterator[T | None]]: ...


@overload
def remote_views[T, S: Mapping[str, Any]](
    connect: Callable[[], PythonClient],
    object_id: ObjectId,
    project: Callable[[S], T],
    *,
    as_type: type[ObjectHandle[S]],
    retry: tuple[float, float] | None = None,
    life: ObjectLife | None = None,
) -> contextlib.AbstractAsyncContextManager[AsyncIterator[T | None]]: ...


def remote_views(
    connect: Callable[[], PythonClient],
    object_id: ObjectId,
    project: Callable[[Any], object],
    *,
    as_type: type[ObjectHandle[Any]] | None = None,
    retry: tuple[float, float] | None = None,
    life: ObjectLife | None = None,
) -> contextlib.AbstractAsyncContextManager[AsyncIterator[object]]:
    """观察另一个 Runtime 里的对象，只在投影变化时产出；看不见时产出一次 ``None``。

    返回的上下文可以直接交给 :meth:`hypermorph.runtime.Runtime.attach`，连接随那条来源结束。

    :param connect: 建立到远端 Runtime 的客户端；每次重连调用一次。
    :param object_id: 远端对象的身份。
    :param project: 从远端对象的完整状态取出关心的部分。
    :param as_type: 应用生成的具体句柄类型。给出时以它取得对象（契约不符按失联重试），
        投影收到领域值；省略时投影收到动态句柄交付的线上形状。
    :param retry: 重连的最短与最长间隔，单位秒；每次失败翻倍，收到一帧后复位。
        ``None`` 是 ``DEFAULT_RETRY``（0.05 到 2 秒）：要往下传“默认”的装配写 ``None``，
        不必去取这个常量。
    :param life: 目录给出的预期一生。连接暂时失联仍重连；对象已经结束或被替换时交付
        ``None`` 并结束来源。省略时按对象身份继续跟随同名重开的实例。
    """

    return _remote_views(connect, object_id, project, as_type, DEFAULT_RETRY if retry is None else retry, life)


@contextlib.asynccontextmanager
async def _remote_views(
    connect: Callable[[], PythonClient],
    object_id: ObjectId,
    project: Callable[[Any], object],
    as_type: type[ObjectHandle[Any]] | None,
    retry: tuple[float, float],
    life: ObjectLife | None,
) -> AsyncIterator[AsyncIterator[object]]:
    send, receive = anyio.create_memory_object_stream[object](0)
    # 任务组会把穿过它的错误包进 ExceptionGroup，哪怕只有上下文主体出错；投影的
    # 错误经迭代器在主体里抛出，要原样交给调用方，所以先接住、离开任务组再抛。
    # 取消不是 Exception，照常穿过。
    failure: Exception | None = None
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(_Follower(connect, object_id, project, as_type, retry, send, life).run)
        try:
            # 交出的迭代器与它读的接收端都由这里收尾：调用方读到一半离开时，离开 async for 不关闭生成器；
            # 一次都没迭代过时，生成器里也从未进入接收端。
            async with receive, contextlib.aclosing(_deliveries(receive)) as deliveries:
                yield deliveries
        except Exception as error:
            failure = error
        finally:
            tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure


@dataclass(frozen=True, slots=True)
class _Failure:
    """投影函数的错误经内存流交给迭代器，在消费者那里抛出。"""

    error: Exception


async def _deliveries(receive: MemoryObjectReceiveStream[object]) -> AsyncGenerator[Any]:
    async for item in receive:
        if isinstance(item, _Failure):
            raise item.error
        yield item


@dataclass
class _Follower:
    """连接、观察、重连，产出交给内存流；消费者不再读时结束。"""

    connect: Callable[[], PythonClient]
    object_id: ObjectId
    project: Callable[[Any], object]
    as_type: type[ObjectHandle[Any]] | None
    retry: tuple[float, float]
    send: MemoryObjectSendStream[object]
    life: ObjectLife | None
    delay: float = field(init=False)
    # 上一次交付的是 None 时，失联仍在继续，没有新的事实要交付或记录。一开始什么
    # 也没交付过：第一次就连不上也是消费者需要知道的基线。
    lost: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.delay = self.retry[0]

    async def run(self) -> None:
        async with self.send:
            while True:
                try:
                    if not await self._observe():
                        return
                    reason = "observation ended"
                except anyio.BrokenResourceError:
                    return
                except Exception as error:
                    reason = f"{type(error).__name__}: {error}"
                if not self.lost:
                    logger.warning("remote view of %r lost: %s", self.object_id, reason)
                    self.lost = True
                    try:
                        await self.send.send(None)
                    except anyio.BrokenResourceError:
                        return
                await anyio.sleep(self.delay)
                self.delay = min(self.delay * 2, self.retry[1])

    async def _observe(self) -> bool:
        """一次连接上的观察；投影出错时把错误交给消费者，返回 False 不再重连。"""

        try:
            return await self._observe_life()
        except ObjectNotFoundError:
            if self.life is None:
                raise
            return await self._end_life()

    async def _end_life(self) -> bool:
        if not self.lost:
            await self.send.send(None)
        return False

    async def _observe_life(self) -> bool:
        seen: object = _NOTHING
        async with self.connect() as client:
            handle = await client.get(self.object_id) if self.as_type is None else await client.get(self.object_id, as_type=self.as_type)
            async with handle.observe() as states:
                if self.life is not None and (await client.get(self.object_id)).descriptor.life != self.life:
                    return await self._end_life()
                async for state in states:
                    try:
                        # 只读视图：投影读到哪个字段才复制哪个（与 Runtime.views 相同）。
                        view = self.project(state.state)
                    except Exception as error:
                        await self.send.send(_Failure(error))
                        return False
                    if view != seen:
                        seen = view
                        self.delay = self.retry[0]
                        self.lost = False
                        await self.send.send(view)
        return True if self.life is None else await self._end_life()


_NOTHING = object()
