"""合同检查：接收一样业务与能让它跑起来的对面，验证托管的承诺对它都还成立。

为什么要它、查哪些，见 :ref:`托管：会吐流的东西交给一位管家::合同检查`。

新业务接上以后，把它写成一个 :class:`Case`，跑一遍 :data:`CHECKS`。检查不认识应用的名字：``Case.open`` 是开一位管家的
函数，检查给它 Runtime、在新目录里开好的档案与一个身份；公共配置、秘密、借来的资源与照剧本吐的对面由这个函数自己带上。这样业务没有的条件在 ``Case``
里给空（``finite``、``failing`` 为 None，``uses_settings`` 为 False），对应的那一项就跳过；跑到的都过，就说明它真的
接上了托管。检查不依赖 pytest，失败抛 ``AssertionError``。

每一项在给它的目录里开自己的 Runtime 与档案，所以每一项要一个新的空目录：复用上一轮的，“退出时中断”会读到上一轮
留下的行。

.. code-block:: python

   for check in CHECKS:
       with tempfile.TemporaryDirectory() as directory:
           await check(case, Path(directory))
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import anyio
from pydantic import BaseModel

from hypermorph.runtime import Runtime

from .archive import Archive, open_archive
from .hosting import Business, Detail, Hosting, Record

#: 等一件走到某个样子最多多久（秒）：只防挂住，不兼作断言。
WAIT = 15.0

#: 检查给管家的身份。
STEWARD = "steward"

#: 开一位管家：给 Runtime、打开着的档案与身份，交回打开的管家（通常是包着 :func:`~hypermorph.hosting.application.host` 的应用）。
type Opener = Callable[[Runtime, Archive, str], AbstractAsyncContextManager[Hosting]]


@dataclass(frozen=True)
class Case:
    """一样业务与让它跑起来的条件。

    :ivar open: 开一位列出这样业务的管家；开门时的公共配置（要连得上对面）、秘密与借来的资源由它带上。
    :ivar business: 被检查的业务。
    :ivar endless: 一件吐得够久的参数：来得及半途取消、来得及在管家退出时还在飞。
    :ivar finite: 一件会自己读完的参数；这样业务的东西从不自己结束时为 None（一直跟着吐的日志、一位小管家），
        “读完”那一项随之跳过。
    :ivar failing: 改哪几项公共配置能让 ``finite``（没有时是 ``endless``）以失败结束；业务发不出失败时为 None，
        “失败带原因”那一项随之跳过。
    :ivar uses_settings: 这样业务在发出的那一刻向手要配置；不取配置时为 False，“配置只影响之后发出的”那一项随之跳过。
    """

    open: Opener
    business: Business[Any]
    endless: BaseModel
    finite: BaseModel | None = None
    failing: Mapping[str, Any] | None = None
    uses_settings: bool = True


@asynccontextmanager
async def _open(case: Case, directory: Path, runtime: Runtime) -> AsyncIterator[Hosting]:
    async with open_archive(directory / "archive.db") as archive, case.open(runtime, archive, STEWARD) as hosting:
        yield hosting


async def _until(runtime: Runtime, predicate: Callable[[Mapping[str, Any]], object]) -> Mapping[str, Any]:
    with anyio.fail_after(WAIT):
        async with aclosing(runtime.views(STEWARD, dict)) as states:
            async for state in states:
                if predicate(state):
                    return state
    raise AssertionError("管家的观察在条件成立之前结束")


async def _value(runtime: Runtime, command: Callable[..., object], *arguments: object, **keywords: object) -> object:
    return (await runtime.submit(command, *arguments, **keywords)).value


async def _arrange(runtime: Runtime, hosting: Hosting, group: str, business: Business[Any], item: BaseModel) -> str:
    [task_id] = cast(list[str], await _value(runtime, hosting._arrange, group, business, [item]))
    await runtime.submit(hosting.start, group)
    return task_id


def _flowing(task_id: str) -> Callable[[Mapping[str, Any]], bool]:
    # 已经吐出东西：输出长了，或者报了此刻的样子。
    def check(state: Mapping[str, Any]) -> bool:
        flight = state["flights"].get(task_id)
        return flight is not None and bool(any(flight["streams"].values()) or flight["now"] is not None)

    return check


def _landed(task_id: str) -> Callable[[Mapping[str, Any]], bool]:
    return lambda state: task_id not in state["flights"] and any(row["id"] == task_id for row in state["recent"])


def _row(state: Mapping[str, Any], task_id: str) -> Mapping[str, Any]:
    return next(row for row in state["recent"] if row["id"] == task_id)


async def _record(hosting: Hosting, runtime: Runtime, task_id: str) -> Record:
    rows = cast(list[Record], await _value(runtime, hosting.history))
    return next(row for row in rows if row["id"] == task_id)


async def completes_and_is_archived(case: Case, directory: Path) -> None:
    """一件自己读完：结局是完成，各条输出、最后一版此刻与配置版本进档案，``detail`` 从档案交回同样的全文与此刻。"""

    if case.finite is None:
        return
    async with Runtime() as runtime, _open(case, directory, runtime) as hosting:
        task_id = await _arrange(runtime, hosting, "合同", case.business, case.finite)
        state = await _until(runtime, _landed(task_id))
        assert _row(state, task_id)["ending"] == "completed", _row(state, task_id)
        record = await _record(hosting, runtime, task_id)
        assert record["ending"] == "completed" and record["error"] is None, record
        assert (record["version"] is not None) == case.uses_settings, record
        detail = cast(Detail, await _value(runtime, hosting.detail, task_id))
        assert any(text.endswith(_row(state, task_id)["excerpt"]) for text in detail["streams"].values()), (detail, _row(state, task_id))
        assert detail["now"] == record["now"], (detail, record)


async def keeps_the_whole_unit(case: Case, directory: Path) -> None:
    """一次飞行没落地，它的全文都是此刻（:ref:`板上只放此刻`）：板上的每一条输出只往后长、从不被裁，落地以后档案里每一条的全文以板上看到的每一版开头；板上有过此刻的，档案里也有最后一版此刻。"""

    if case.finite is None:
        return
    seen: list[Mapping[str, Any]] = []
    async with Runtime() as runtime, _open(case, directory, runtime) as hosting:
        task_id = await _arrange(runtime, hosting, "合同", case.business, case.finite)
        with anyio.fail_after(WAIT):
            async with aclosing(runtime.views(STEWARD, lambda state: state["flights"].get(task_id))) as flights:
                # 这一件落地以后投影是 None；读得慢、一版都没赶上的，只比档案里的全文。
                async for flight in flights:
                    if flight is None:
                        break
                    seen.append(flight)
        await _until(runtime, _landed(task_id))
        detail = cast(Detail, await _value(runtime, hosting.detail, task_id))
        landed = {"streams": detail["streams"], "now": detail["now"]}
        for before, after in zip(seen, [*seen[1:], landed], strict=True):
            for name, text in before["streams"].items():
                assert after["streams"].get(name, "").startswith(text), (name, before, after)
        # 观察只交最终一致的值，看到的最后一版未必是落地前的最后一版；只断言板上有过此刻的，档案里也有。
        if any(flight["now"] is not None for flight in seen):
            assert detail["now"] is not None, detail


async def cancels_midway(case: Case, directory: Path) -> None:
    """吐到一半按取消：线停下、清理完，结局是已取消，档案也是。"""

    async with Runtime() as runtime, _open(case, directory, runtime) as hosting:
        task_id = await _arrange(runtime, hosting, "合同", case.business, case.endless)
        await _until(runtime, _flowing(task_id))
        await runtime.submit(hosting.cancel, task_id)
        state = await _until(runtime, _landed(task_id))
        assert _row(state, task_id)["ending"] == "cancelled", _row(state, task_id)
        assert (await _record(hosting, runtime, task_id))["ending"] == "cancelled"


async def fails_with_a_reason(case: Case, directory: Path) -> None:
    """配置让它失败时：结局是失败，原因写在落地与档案里。"""

    if case.failing is None:
        return
    async with Runtime() as runtime, _open(case, directory, runtime) as hosting:
        await runtime.submit(hosting.configure, **case.failing)
        task_id = await _arrange(runtime, hosting, "合同", case.business, case.finite or case.endless)
        state = await _until(runtime, _landed(task_id))
        row = _row(state, task_id)
        assert row["ending"] == "failed" and row["error"], row
        record = await _record(hosting, runtime, task_id)
        assert record["ending"] == "failed" and record["error"] == row["error"], record


async def later_requests_take_the_new_settings(case: Case, directory: Path) -> None:
    """配置改了只影响之后发出的：在飞的那一件仍记着它出发时的版本。

    改的是并发上限：它是每位管家都有的公共配置（核心自己用它），这一项因此不认识任何一类对面。调高一个名额，在飞的不受
    影响，后来的那一件照样拿得到名额。
    """

    if not case.uses_settings:
        return
    async with Runtime() as runtime, _open(case, directory, runtime) as hosting:
        first = await _arrange(runtime, hosting, "先", case.business, case.endless)
        state = await _until(runtime, lambda state: (state["flights"].get(first) or {}).get("version") is not None)
        before = state["flights"][first]["version"]
        after = await _value(runtime, hosting.configure, concurrency=state["concurrency"] + 1)
        assert after == before + 1
        second = await _arrange(runtime, hosting, "后", case.business, case.endless)
        state = await _until(runtime, lambda state: (state["flights"].get(second) or {}).get("version") is not None)
        assert (state["flights"][first]["version"], state["flights"][second]["version"]) == (before, after), state["flights"]
        for task_id in (first, second):
            await runtime.submit(hosting.cancel, task_id)
        await _until(runtime, lambda state: not state["flights"])
        versions = {task_id: (await _record(hosting, runtime, task_id))["version"] for task_id in (first, second)}
        assert versions == {first: before, second: after}, versions


async def interrupted_on_exit_and_not_resent(case: Case, directory: Path) -> None:
    """管家退出时还在飞的写成中断；下次开门不重发它，编号接着往下发，死在途中没写完的也标成中断。"""

    # 档案在两生之间一直开着：它是应用借给管家的，管家这一生结束不关它。
    async with open_archive(directory / "archive.db") as archive:
        task_id = ""
        async with Runtime() as runtime, case.open(runtime, archive, STEWARD) as hosting:
            task_id = await _arrange(runtime, hosting, "合同", case.business, case.endless)
            await _until(runtime, _flowing(task_id))
        assert [(row["id"], row["ending"]) for row in archive.history(STEWARD, None, 10)] == [(task_id, "interrupted")]
        # 进程被杀、来不及写的一件：档案里还写着飞行中。
        lost = f"task-{archive.last_issued(STEWARD) + 1}"
        archive.begin(STEWARD, lost, group="合同", business=case.business.name, params=case.endless.model_dump(mode="json"), started=0.0)
        async with Runtime() as runtime, case.open(runtime, archive, STEWARD) as hosting:
            state = await _until(runtime, lambda state: True)
            assert state["flights"] == {} and [row["ending"] for row in state["recent"]] == ["interrupted", "interrupted"], state["recent"]
            [fresh] = cast(list[str], await _value(runtime, hosting._arrange, "下一组", case.business, [case.endless]))
            assert fresh == f"task-{int(lost.removeprefix('task-')) + 1}", (fresh, lost)


#: 全部检查，按这个次序跑；拿不到的条件（没有会自己读完的、发不出失败、不取配置）由那一项自己跳过。
CHECKS: tuple[Callable[[Case, Path], Awaitable[None]], ...] = (
    completes_and_is_archived,
    keeps_the_whole_unit,
    cancels_midway,
    fails_with_a_reason,
    later_requests_take_the_new_settings,
    interrupted_on_exit_and_not_resent,
)
