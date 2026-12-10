"""对象组：对象开在哪个块里，就由那个块的退出结束。

# 对象由打开它的块结束

应用接收宿主的 Runtime（:ref:`宿主持有应用`），它打开的对象要在它退出时结束：工作台里局部
关闭一个应用时宿主还活着，留下的对象与挂在上面的来源会继续运行，同一个应用再次进入时撞上
``DuplicateObjectError``。宿主替应用关掉它开过的对象，读者就看不出资源由谁释放；对象组把这件事
写进结构，与任务组管任务一样::

    async with runtime.object_group() as objects:
        desk = objects.open("desk", QueueDesk())
        runtime.attach(ticks(2.0), into=desk._on_tick)
        ...

组退出时按打开的反序结束仍开着的对象，与 ``AsyncExitStack`` 的后进先出一致；正文失败也照样
结束，失败照常传出。运行期间打开、中途结束的对象（信号楼里驶离的列车）用 :meth:`~hypermorph.runtime.ObjectGroup.close`
结束。挂在对象上的来源随对象结束，不必另外管。

结束这些对象是组拥有的收尾（:ref:`拥有者的退出等收尾做完`）：asyncio 的原生 ``Task.cancel()`` 打在其中一个对象的
结束上，组照样等它结束完、再关余下的，最后才交出取消；一个对象的结束失败了，组同样接着关余下的，失败与正文的
异常、那一份取消一起交出。

组只结束仍以同一个实例开着的对象：对象已经结束（Runtime 关闭，或别处用 ``close_object`` 结束了
它），或者这个身份已经换成另一个实例时，组不碰它。判断按实例，不按身份：身份可以重新打开，
实例不会混淆。别处的 ``close_object`` 正在结束它（已离开目录，来源、工作或最终帧还没完）时，组的退出
等那一生结束，不另关一次：组退出就是这些对象都结束了的凭证，外层据此释放下一层资源。

打开它的块以后还要按身份找回它，例如看着目录、为每个开着的 kernel 起一份监督：组交回它此刻持有的那一生
（:meth:`~hypermorph.runtime.ObjectGroup.get`），块里不必另存一张“身份到实例”的表，那张表会与组已经知道的事实各自
走偏。只交这个组持有、且仍是 Runtime 当前记录的那一生：不在组里、已经结束、身份已换成下一生，或给了 ``life`` 而
不是那一生，都以 ``ObjectNotFoundError`` 拒绝。它是同步的读取，不进事务；拿到的实例与 ``open`` 交回的是同一个，
公开字段照旧只能在事务里写（:ref:`记录属于事务，不属于实例`）。考虑过在 Runtime 上按身份取实例：手里有 Runtime 的
代码都能拿到别人打开的对象，资源由谁持有就从结构上读不出来了；只给打开它的块，等于把 ``open`` 的返回值留到以后再取。

在事务里（例如借琴房的命令）经组打开的对象，与 :meth:`~hypermorph.runtime.Runtime.open` 一样随这次
提交生效（见 :ref:`live::对象之间的消息`）：组在提交时才登记它，事务失败时组里没有它。组在这次事务提交
之前退出，打开的对象就没有人结束，这次事务因此失败。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Self

import anyio

from hypermorph.commands import ObjectId
from hypermorph.objects.descriptors import ObjectLife
from hypermorph.objects.live import LiveObject, opened_as

from .exits import OwnedExit
from .lifecycle import ObjectNotFoundError
from .object import OpenedObject

if TYPE_CHECKING:
    from .runtime import Runtime


class ObjectGroup:
    """一个 ``async with`` 块打开的对象；块退出时结束其中仍开着的，后开先关。

    由 :meth:`hypermorph.runtime.Runtime.object_group` 创建；规则见 :ref:`对象由打开它的块结束`。
    """

    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime
        self._opened: dict[ObjectId, LiveObject] = {}
        self._phase: str = "new"

    async def __aenter__(self) -> Self:
        if self._phase != "new":
            raise RuntimeError("an object group can only be entered once")
        self._phase = "open"
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self._phase = "closed"
        opened, self._opened = self._opened, {}
        ending = OwnedExit(exc if isinstance(exc, BaseException) else None)
        # 屏蔽：退出可能正是因为取消，结束对象要排空它的工作，不能半途而废。原生取消由 close_object 自己等完
        # 那一生再交出，组记下它，接着关余下的。
        with anyio.CancelScope(shield=True):
            for object_id, instance in reversed(opened.items()):
                try:
                    await self._end(object_id, instance)
                except asyncio.CancelledError as cancel:
                    ending.cancelled(cancel)
                except BaseException as failure:
                    ending.add(failure)
        ending.deliver("the object group's body and closing its objects failed")

    def open[T: LiveObject](self, object_id: ObjectId, instance: T) -> T:
        """以 ``object_id`` 打开实例并交给这个组，返回实例本身；规则与 :meth:`Runtime.open` 相同。

        在事务里打开时，对象与组的登记都随这次提交生效（见 :ref:`对象由打开它的块结束`）。

        :raises RuntimeError: 组还没有进入，或已经退出：组外打开的对象没有人结束。
        """

        if self._phase != "open":
            raise RuntimeError("open objects inside `async with runtime.object_group()`")
        self._runtime._open(object_id, instance, self)
        return instance

    def get[T: LiveObject](self, object_id: ObjectId, *, as_type: type[T], life: ObjectLife | None = None) -> T:
        """交回这个组此刻以 ``object_id`` 持有的那一生的实例（见 :ref:`对象由打开它的块结束`）。

        :param as_type: 实例应当是的类型。
        :param life: 只要这一生；目录里读到的身份与一生，可能已经被同名的下一生换掉。
        :raises ObjectNotFoundError: 这个身份不在组里、已经结束、已换成别的实例，或不是 ``life`` 那一生。
        :raises TypeError: 实例不是 ``as_type``。
        """

        instance = self._opened.get(object_id)
        record = None if instance is None else opened_as(instance)
        if not isinstance(record, OpenedObject) or self._runtime._records.get(object_id) is not record:
            raise ObjectNotFoundError(f"object {object_id!r} is not open in this group")
        if life is not None and record.descriptor.life != life:
            raise ObjectNotFoundError(f"object {object_id!r} is open in another life than {life}")
        if not isinstance(instance, as_type):
            raise TypeError(f"object {object_id!r} is {type(instance).__qualname__}, not {as_type.__qualname__}")
        return instance

    async def close(self, object_id: ObjectId) -> None:
        """结束组里的一个对象，与 :meth:`Runtime.close_object` 相同；它随即离开这个组。

        :raises ObjectNotFoundError: 这个身份不是由这个组打开的。
        :raises RuntimeReentrancyError: 在事务里调用，或来源结束它自己喂的这一生；对象仍归这个组。
        """

        instance = self._opened.get(object_id)
        if instance is None:
            raise ObjectNotFoundError(f"object {object_id!r} was not opened by this group")
        # 先认环再摘登记：被拒绝的对象仍归这个组，由组的退出结束；别处正在结束这一生时，_end 会等它，同样是环。
        record = opened_as(instance)
        if isinstance(record, OpenedObject):
            self._runtime._check_reentry(object_id)
            self._runtime._refuse_feeding_source(record)
        del self._opened[object_id]
        await self._end(object_id, instance)

    async def _end(self, object_id: ObjectId, instance: LiveObject) -> None:
        """结束组里以 ``instance`` 打开的那一生：还在目录里就关；别处的 ``close_object`` 正在结束它，就等它结束。

        已经结束了，或者这个身份已经换成另一个实例，组不碰它（:ref:`对象由打开它的块结束`）。
        """

        record = opened_as(instance)
        if not isinstance(record, OpenedObject) or record.object_id != object_id:
            return
        if self._runtime._records.get(object_id) is record:
            await self._runtime.close_object(object_id)
        elif record.closing is not None:
            ending = OwnedExit(None)
            await ending.wait(record.closing.wait)
            ending.deliver("object close")

    @property
    def _accepting(self) -> bool:
        """组还在块里：此刻打开的对象有人结束。"""

        return self._phase == "open"

    def _adopt(self, object_id: ObjectId, instance: LiveObject) -> None:
        """Runtime 装入经这个组打开的对象时登记它；事务里的打开在提交时才登记。"""

        self._opened[object_id] = instance
