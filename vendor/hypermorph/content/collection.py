"""回收：还有值引用它，它就活着；连续没人引用满宽限才删（:ref:`二进制的值：大的挪到行外` 的“活多久”）。

活着的集合是两部分的并：Runtime 里开着的对象此刻的状态里的引用，与登记过的持有者（存储的行）交回的引用。引用的个数
不存，每一次扫都从状态与行重新推出（“派生的不存”）。
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import NamedTuple

import anyio

from hypermorph.content.references import carries_content, references
from hypermorph.content.store import ContentStore
from hypermorph.objects.public_values import wire_value
from hypermorph.runtime import ObjectNotFoundError, Runtime, RuntimeClosedError
from hypermorph.runtime.exits import OwnedExit, body_error

logger = logging.getLogger(__name__)


class Unreferenced(NamedTuple):
    """一份没人引用的字节：从哪一刻起（单调钟），那时它最后一次放进是第几号。"""

    since: float
    put: int


class ContentCollector:
    """回收的一步一步：:meth:`sweep` 扫一次，:func:`open_content` 每过宽限的一半调一次。

    它记着每份没人引用的字节从什么时候起没人引用（第一次扫到的那一刻），连同那时它最后一次放进的序号；满了宽限才删。
    宽限是两个空隙的上限：字节先到、命令后到；一份引用从一个对象转到另一个对象，中间隔着两次提交。

    :param grace: 宽限（秒）。
    """

    def __init__(self, runtime: Runtime, contents: ContentStore, grace: float) -> None:
        self.runtime = runtime
        self.contents = contents
        self.grace = grace
        self.unreferenced: dict[str, Unreferenced] = {}

    async def live(self) -> set[str]:
        """此刻还被引用的摘要：开着的对象的状态里的，加上每个持有者交回的。"""

        found: set[str] = set()
        for descriptor in self.runtime.objects():
            definitions = descriptor.schema_definitions or {}
            fields = [item for item in descriptor.fields if carries_content(item.value_schema, definitions)]
            if not fields or descriptor.object_id is None:
                continue
            try:
                snapshot = await self.runtime.snapshot(descriptor.object_id)
            except ObjectNotFoundError:
                # 两步之间结束了：它留存的值在存储的行里，不留存的随它而去。
                continue
            for item in fields:
                found |= references(item.value_schema, wire_value(snapshot[item.name]), definitions)
        for holder in tuple(self.contents.holders):
            found |= set(await holder())
        return found

    async def sweep(self, now: float) -> list[str]:
        """扫一次：活着的不记，第一次扫到没人引用的记下这一刻，没人引用满宽限的删掉。

        最后一次放进的序号与记下的不同，说明之后又有人放进了同样的字节，从这一次重新算。问不出活着的集合（某个持有者失败、
        Runtime 正在关闭）时这一次什么都不删：不知道谁还引用着，就不能删。

        :param now: 这一刻，单调钟的秒数：只与这个回收器自己记下的时刻相减，不与墙上时间或文件的时刻比。
        :returns: 这一次删掉的摘要。
        """

        try:
            live = await self.live()
        except RuntimeClosedError:
            return []
        listing = await anyio.to_thread.run_sync(self.contents.listing)
        removed: list[str] = []
        for digest in set(self.unreferenced) - set(listing):
            del self.unreferenced[digest]
        for digest, put in listing.items():
            seen = self.unreferenced.get(digest)
            if digest in live:
                self.unreferenced.pop(digest, None)
            elif seen is None or put != seen.put:
                self.unreferenced[digest] = Unreferenced(now, put)
            elif now - seen.since >= self.grace:
                if await anyio.to_thread.run_sync(partial(self.contents.remove, digest, last_put=put)):
                    removed.append(digest)
                del self.unreferenced[digest]
        return removed


@asynccontextmanager
async def open_content(runtime: Runtime, root: str | os.PathLike[str], *, grace: float) -> AsyncIterator[ContentStore]:
    """打开一个内容仓并起它的回收；交出的内容仓给 ``create_app(contents=…)``、``open_store(contents=…)`` 与应用自己用。

    内容仓在最外层进入、最后退出：存储与业务对象引用它，它比它们活得久。回收每过 ``grace`` 的一半扫一次，第一次在打开时；
    进程重新开门时内存里还没有引用，库外的那些照同一条规则满宽限再删，不做特别的开门清扫。

    退出时先停下回收、等它收尾完，再放下根上的锁：asyncio 的原生 ``Task.cancel()`` 也截不断这份等待，等完以后才交出
    （:ref:`拥有者的退出等收尾做完`）。

    :param grace: 没人引用的字节多久以后才删（秒）。等多久取决于业务里上传与命令隔得多远，SDK 不替它挑。
    :raises ContentLockedError: 根被另一个进程占着。
    """

    if not grace > 0:
        raise ValueError(f"grace={grace!r}: give how many seconds unreferenced bytes are kept, more than 0")
    with ContentStore(root) as contents:
        collector = ContentCollector(runtime, contents, grace)
        body: BaseException | None = None
        ending = OwnedExit(None)
        try:
            async with anyio.create_task_group() as collection:
                collecting = collection.start_soon(_collect, collector)
                try:
                    yield contents
                except Exception as error:
                    # 任务组会把穿过它的错误包进 ExceptionGroup，哪怕只有正文出错；正文的错误要原样交给调用方，
                    # 所以先接住、离开任务组再抛（贡献指南“协程、取消与资源结束”）。取消不是 Exception，照常穿过。
                    body = error
                except BaseException as error:
                    # 记下穿过的取消：退出途中再来的取消才认得出是同一次退出里重复的请求。回收任务自己失败时任务组
                    # 叫醒正文的那一份不是调用方的取消，不记，交出的是回收的失败。
                    body = body_error(collection, error)
                    raise
                finally:
                    ending = OwnedExit(body)
                    collection.cancel_scope.cancel()
                    # 回收停下、收尾完才往下走：任务组退出时没有子任务要等，等的这一段原生取消截不断。
                    await ending.wait(collecting.wait)
        except BaseExceptionGroup as cleanup:
            # 回收任务自己失败了（缺陷）：与正文的错误、退出途中的取消一起交出。
            for failure in cleanup.exceptions:
                ending.add(failure)
        except asyncio.CancelledError as cancel:
            # 穿过任务组的正文取消，或任务组退出时最后一个检查点上来的原生取消。
            if cancel is not body:
                ending.cancelled(cancel)
        ending.deliver("content store body and cleanup failures")
        if body is not None:
            raise body


async def _collect(collector: ContentCollector) -> None:
    while True:
        try:
            await collector.sweep(anyio.current_time())
        except Exception:
            # 一次扫失败（某个持有者读库出错）不该带倒应用：什么都没删，下一次再扫。
            logger.exception("collecting the content store %s failed; nothing was removed", collector.contents.root)
        await anyio.sleep(collector.grace / 2)
