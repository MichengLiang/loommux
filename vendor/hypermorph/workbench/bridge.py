"""把线程 Future 接到调用者的事件循环，等待不占用 worker thread。

宿主固定运行在独立的 asyncio 线程。Future 回调只向调用方事件循环登记
通知，不等待通知执行。同步等待会使宿主线程与正在提交 portal 操作的调用方
互等。后端差异集中在此处，asyncio 的 call_soon_threadsafe 与 TrioToken 的
run_sync_soon 都允许通知线程立即返回；观察等待不占用 worker thread。
"""

from __future__ import annotations

import logging
from asyncio import AbstractEventLoop
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from functools import partial
from inspect import isawaitable
from threading import Lock, get_ident
from typing import cast, overload

import anyio
from anyio.from_thread import BlockingPortal

logger = logging.getLogger(__name__)


async def wait_future[T](future: Future[T]) -> T:
    """在调用者的事件循环里等待线程 Future 完成并取出结果；取消只结束这次等待，不取消 Future。"""

    native_token = anyio.lowlevel.current_token().native_token
    thread_id = get_ident()
    ready = anyio.Event()

    if isinstance(native_token, AbstractEventLoop):
        notify = native_token.call_soon_threadsafe
        finished_errors = (RuntimeError,)
    else:
        from trio import RunFinishedError
        from trio.lowlevel import TrioToken

        notify = cast(TrioToken, native_token).run_sync_soon
        finished_errors = (RunFinishedError,)

    def completed(_: Future[T]) -> None:
        if get_ident() == thread_id:
            ready.set()
        else:
            try:
                notify(ready.set)
            except finished_errors:
                # 调用者的整个运行环境已结束，结果仍属于 Future/Runtime；
                # 原环境中的 Event 已经没有消费者。
                pass

    future.add_done_callback(completed)
    await ready.wait()
    return future.result()


async def _settle[T](function: Callable[[], T | Awaitable[T]], outcome: Future[T]) -> None:
    """在宿主线程里运行函数，把结果或失败写进调用方持有的结果容器。

    只有宿主一侧的取消（调用方取消了这次 portal 调用）以异常离开：portal 会把不是 ``Exception`` 的异常
    再抛进自己的任务组（anyio ``BlockingPortal._call_func``：“Let base exceptions fall through”），宿主任务
    也在那个任务组里，随之被取消，整个工作台就结束了。应用与领域交出的失败，不论是不是 ``Exception``，
    只属于发起这次调用的一方，所以写进结果容器，不经过 portal。
    """

    try:
        result = function()
        if isawaitable(result):
            result = await result
    except anyio.get_cancelled_exc_class():
        outcome.cancel()
        raise
    except BaseException as error:
        outcome.set_exception(error)
    else:
        outcome.set_result(cast(T, result))


class Bridge:
    """只转换操作与等待位置，不改变 Runtime 的执行与结果合同。

    结果由 Bridge 自己的 Future 承载，不用 portal 交回的那个：portal 的 Future 一旦先被调用方取消，
    宿主随后算出的结果就被丢掉，而宿主一侧已经认为交出去了；自己的容器在调用方离开以后照样收下它。
    """

    def __init__(self, portal: BlockingPortal) -> None:
        self.portal = portal
        self.closed = False
        # 调用方走开以后交还的失败，由工作台关闭交付；关闭取走以后为 None。回调在单元格或宿主线程里到达，
        # 关闭在自己的线程里取，所以由锁守着。
        self._unclaimed: list[BaseException] | None = []
        self._unclaimed_lock = Lock()

    @overload
    async def call[T](self, function: Callable[[], Awaitable[T]], *, unclaimed: Callable[[BaseException], object] | None = None) -> T: ...

    @overload
    async def call[T](self, function: Callable[[], T], *, unclaimed: Callable[[BaseException], object] | None = None) -> T: ...

    async def call[T](self, function: Callable[[], T | Awaitable[T]], *, unclaimed: Callable[[BaseException], object] | None = None) -> T:
        """在宿主线程里运行 ``function``，把结果交给调用方。

        :param unclaimed: 调用方没读到结果就走开时，失败交给谁。宿主一侧在两种时刻都已认为结果交了出去：
            失败已经写进容器、单元格读它之前被取消；或者单元格先取消了 portal 那一侧，宿主一侧的函数恰好已经
            算完，没看见这次取消（命令那一路 Runtime 已认领了结果，进入那一路走的是“调用方还在等”）。此后只有
            单元格这一侧拿得到这份失败，所以由它交还。宿主一侧看见了取消时，容器被取消，这里什么都不交，
            由宿主一侧自己处理。只有合同要求失败在调用方离开以后仍要交付的入口才声明它。
        """

        await anyio.lowlevel.checkpoint_if_cancelled()
        # AnyIO 4.16 起有 BlockingPortal.call_async：从另一个事件循环调用 portal，调用方的取消传到 portal 那一侧，几乎就是
        # 这里与 wait_future 手接的这一段。还不能换成它：abandon_on_cancel=False 时调用方要等宿主一侧收尾才放行，True 时
        # 宿主随后算出的结果与失败被丢下；这里要的是调用方立刻走开、宿主算出的失败仍经 unclaimed 交还。call_async 哪天能
        # 把放下的结果交出来，结果容器与 wait_future 就可以换成它。
        outcome: Future[T] = Future()
        task = self.portal.start_task_soon(_settle, function, outcome)
        try:
            return await wait_future(outcome)
        except anyio.get_cancelled_exc_class():
            task.cancel()
            if unclaimed is not None:
                outcome.add_done_callback(partial(_hand_back, unclaimed))
            raise

    def call_sync[T](self, function: Callable[[], T]) -> T:
        """从宿主线程以外的同步代码调用；结果合同与 :meth:`call` 相同。"""

        outcome: Future[T] = Future()
        self.portal.call(_settle, function, outcome)
        return outcome.result()

    def keep_for_close(self, error: BaseException) -> bool:
        """把调用方没读到的失败留给工作台关闭交付；关闭已经取走时没有领取者了，当场以 ERROR 写下。

        :returns: 留给了关闭。
        """

        with self._unclaimed_lock:
            if self._unclaimed is not None:
                self._unclaimed.append(error)
                return True
        logger.error("a failure arrived after the workbench closed; its caller had stopped waiting", exc_info=error)
        return False

    def take_unclaimed(self) -> list[BaseException]:
        """关闭取走留下的失败；此后再到的由 :meth:`keep_for_close` 写下。"""

        with self._unclaimed_lock:
            taken, self._unclaimed = self._unclaimed or [], None
        return taken

    @overload
    async def call_with[T, **P](self, function: Callable[P, Awaitable[T]], *args: P.args, **kwargs: P.kwargs) -> T: ...

    @overload
    async def call_with[T, **P](self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T: ...

    async def call_with[T, **P](
        self,
        function: Callable[P, T | Awaitable[T]],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        return cast(T, await self.call(partial(function, *args, **kwargs)))


def _hand_back[T](unclaimed: Callable[[BaseException], object], outcome: Future[T]) -> None:
    # 只交失败：没读到的成功值或者已经归宿主（进入成功的应用在名单里），或者没人需要（命令值是调用方自己放下的）。
    if outcome.cancelled():
        return
    error = outcome.exception()
    if error is not None:
        unclaimed(error)
