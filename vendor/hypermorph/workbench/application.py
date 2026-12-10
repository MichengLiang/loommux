"""工作台里的应用句柄：单元格拿到应用交出的值与只结束这一个应用的关闭入口。

持有机制见 :ref:`宿主持有应用`。单元格各是不同的任务，应用由宿主任务组里的一个子任务
持有；工作台里可以同时住着几个应用，一个应用在运行期间失败只结束它自己。
"""

from __future__ import annotations

import logging
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from hypermorph.applications import Application, ClientApplication, HostedApplication, application_name

if TYPE_CHECKING:
    from .bridge import Bridge
    from .host import _HostBase

logger = logging.getLogger(__name__)


def hosted_in_workbench[T](application: Application[T] | ClientApplication[T]) -> HostedApplication[T]:
    """工作台持有一个应用的记录：运行期间的失败当场写下，由 ``aclose()`` 领取。

    应用请求停止（``request_stop``）时只放这一个应用：已经进入就像局部关闭那样让它从 ``yield`` 处退出，它留在宿主
    名单里、``running`` 为假，退出时的失败照样当场写下、由 ``aclose()`` 或宿主关闭领取；还在进入就像宿主关闭那样取消
    进入，``enter()`` 的调用方得知它没交出值就结束了。宿主与别的应用不受影响。
    """

    def ended(error: BaseException | None) -> None:
        # IPython 里没有人会去调 aclose()，不写的话失败要到 kernel 退出才交出。没有失败的自行结束没有原因要交，
        # 由 running 报告。
        if error is not None:
            logger.error("the application %s ended with a failure while running; aclose() delivers it", application_name(application), exc_info=error)

    def stop_requested() -> None:
        if hosted.entered:
            hosted.stop.set()
        else:
            hosted.cancel()

    hosted = HostedApplication(application, on_ended=ended, on_stop_requested=stop_requested)
    return hosted


def entry_failed_after_caller_left(application: Application[Any] | ClientApplication[Any], error: BaseException) -> None:
    """调用方放弃等待 ``enter`` 以后，应用在进入阶段失败：当场写下，由 ``aclose()`` 领取。"""

    # 进入时的失败本该交给 enter 的调用方，它已经走开，进入归宿主。应用什么都没留下——没有句柄，也没有
    # 对象——调用方会以为它还在进入、等着宿主去关，所以与运行期间的失败一样写下。
    logger.error(
        "the application %s failed while entering after its enter() caller stopped waiting; aclose() delivers it",
        application_name(application),
        exc_info=error,
    )


class WorkbenchApplication[T]:
    """工作台或连接的宿主持有的一个应用：``value`` 是应用上下文交出的值，``aclose`` 只结束这一个应用。"""

    def __init__(self, bridge: Bridge, state: _HostBase, hosted: HostedApplication[T]) -> None:
        self._bridge = bridge
        self._state = state
        self._hosted = hosted

    @property
    def value(self) -> T:
        """应用上下文进入时交出的值，例如它打开的对象实例或来源句柄。"""

        return cast(T, self._hosted.value)

    @property
    def running(self) -> bool:
        """应用还在运行：没有局部关闭，没有因失败结束，宿主也没有关闭。

        应用的工作可能自己结束——连着的外部进程退出、来源耗尽后应用抛出——这时它不等任何人关闭就已经
        退出；持有句柄的一方据此知道这个应用交出的东西已经不在了。失败仍由 ``aclose()`` 领取。
        """

        return not self._hosted.done.is_set() and not self._bridge.closed

    async def aclose(self) -> None:
        """退出这个应用的上下文并等待它收束；宿主、Runtime 与其他应用继续活动。

        应用运行期间的失败在这里交付；重复调用领取同一结果。宿主已经关闭时，应用
        已随宿主退出，失败已在宿主关闭处交付。
        """

        if self._bridge.closed:
            return
        # release 已把应用移出宿主名单，宿主关闭不会再交付它的失败；调用方走开时，失败留给关闭。
        await self._bridge.call(partial(self._state.release, self._hosted), unclaimed=self._bridge.keep_for_close)
