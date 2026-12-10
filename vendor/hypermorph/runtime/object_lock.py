"""对象锁：同一对象的事务按到达顺序生效，相邻的只读事务一起进入。

# 只读事务与写事务

写事务改变公开状态，它在锁内等待时，读者若同时进入，会看到写了一半的状态；
所以写事务独占对象。只读事务（``@modifies()`` 的命令、快照读取、观察登记）
读取已提交的状态，什么都不提交，彼此同时进入不会看到对方的中间状态。一条需要
零点几秒的只读命令，例如把配方物化成提示词，就不必让几个同时预览的人排成一列。
只读命令读到的公开字段是它自己事务里的已提交副本（见 :ref:`记录属于事务，不属于实例`），
所以一条违规的只读命令既不会被同时执行的另一条读到，也不会让别人替它被拒绝。

请求按到达顺序排队：队头是写事务时，它等当前持有者全部离开；队头是只读事务时，
它与紧随其后的只读事务一起进入。只读事务不会越过排在前面的写事务，否则预览
一多，写入会一直等下去；同一对象上“先到先生效”的顺序也因此保持不变，只是相邻
的只读请求不再彼此等待。

等待中被取消的请求离开队伍，并让后面的请求重新判断能否进入；已经获准、却在
醒来前被取消的请求，把获得的资格交还。
"""

from __future__ import annotations

from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import anyio
import anyio.lowlevel


@dataclass(eq=False)
class _Request:
    shared: bool
    granted: anyio.Event = field(default_factory=anyio.Event)


class ObjectLock:
    """按到达顺序授予的读写锁，见 :ref:`只读事务与写事务`。

    构造时不创建任何 AnyIO 原语，等待者的事件在需要排队时才创建，所以对象可以在
    Runtime 进入之前打开。
    """

    def __init__(self) -> None:
        self._queue: deque[_Request] = deque()
        self._readers = 0
        self._writing = False

    @asynccontextmanager
    async def shared(self) -> AsyncIterator[None]:
        """与其他只读事务一起持有；排在前面的写事务先进行。"""

        await self._acquire(shared=True)
        try:
            yield
        finally:
            self._leave(shared=True)

    @asynccontextmanager
    async def exclusive(self) -> AsyncIterator[None]:
        """独占持有；等前面的请求与当前持有者全部离开。"""

        await self._acquire(shared=False)
        try:
            yield
        finally:
            self._leave(shared=False)

    async def _acquire(self, *, shared: bool) -> None:
        await anyio.lowlevel.checkpoint_if_cancelled()
        if not self._queue and self._admits(shared):
            self._enter(shared)
            await anyio.lowlevel.cancel_shielded_checkpoint()
            return
        request = _Request(shared)
        self._queue.append(request)
        try:
            await request.granted.wait()
        except BaseException:
            if request.granted.is_set():
                self._leave(shared=shared)
            else:
                self._queue.remove(request)
                self._grant()
            raise

    def _admits(self, shared: bool) -> bool:
        return not self._writing and (shared or self._readers == 0)

    def _enter(self, shared: bool) -> None:
        if shared:
            self._readers += 1
        else:
            self._writing = True

    def _leave(self, *, shared: bool) -> None:
        if shared:
            self._readers -= 1
        else:
            self._writing = False
        self._grant()

    def _grant(self) -> None:
        while self._queue and self._admits(self._queue[0].shared):
            request = self._queue.popleft()
            self._enter(request.shared)
            request.granted.set()
