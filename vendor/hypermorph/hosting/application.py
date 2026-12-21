"""托管的应用：手、开门、配置跟随、监督与每一次飞行（:ref:`托管：会吐流的东西交给一位管家`）。

管家对象是大家看到的、能按的；限流器、秘密与档案是托管的手，对面的资源（连接池、缓存、开一位小管家的入口）是应用借进来的
``resources``，归这里。领域命令只改状态，接上、收掉每一次飞行在事务外做，与运行板同一个分工（:ref:`连续输入与任务结果的关系`）：

* 监督是一个只跟随 ``flights`` 投影的串行循环，自己从不等一次飞行；新出现的一件起一个飞行任务，读到取消中的就请它的
  线停下。飞行任务各自并发，循环读到的那一版可能取在某个飞行交回落地之前——读后合同只对交回的那一方成立
  （:ref:`提交返回以后读到的版本`）——所以循环按编号记着手上的线，记到它在投影里不在为止。
* 每次飞行在自己的任务里 ``async with runtime.attach(...)``（:ref:`接线的块收自己的线`），是这根线结果的唯一领取者，
  接线时不声明 ``on_failure``；照 :class:`~hypermorph.runtime.SourceOutcome` 或失败判定结局，先写档案，再交回落地。
* 应用退出时任务组先取消：每根线由它的作用域收完（:ref:`拥有者的退出等收尾做完`），飞行任务在屏蔽的收尾里把这一件写成
  中断、不交回落地；任务组退出以后，对象组才结束管家。退出不是谁按了取消，不写成 cancelled。
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import Any, cast

import anyio
from anyio.abc import TaskGroup, TaskStatus

from hypermorph.runtime import Runtime, SourceOutcome, SourceTask

from .archive import Archive
from .hosting import RECENT, Business, Ending, Hosting


@dataclass(frozen=True)
class Settings:
    """一次飞行在发出的那一刻取到的配置：管家登记过的那几项公共配置、手里带秘密的值与这一版的号。

    怎样拼成一次调用是业务的事：一个 HTTP 业务把秘密并进请求头，一个模型业务把钥匙交给客户端。
    """

    values: Mapping[str, Any]
    secrets: Mapping[str, str]
    version: int


@dataclass
class Hands[R]:
    """一次飞行手里的东西：托管的那一半，加上应用借进来的 ``resources``。

    托管的那一半对任何对面都一样：Runtime、管家与这一件的身份、限流器、档案、秘密，以及发出时取配置的 :meth:`settings`。
    ``resources`` 是对面的那一半，类型由应用定，托管只借不关（:ref:`手：托管的一半与对面的一半`）。``make`` 是造出
    这位管家的工厂：托管一位同类的小管家的业务要它。

    业务把整个 ``open`` 放在 ``limiter`` 里，拿到名额以后再 ``settings()``：排着等名额的，拿到名额时取到的就是新配置。
    """

    runtime: Runtime
    steward: Hosting
    steward_id: str
    task_id: str
    limiter: anyio.CapacityLimiter
    archive: Archive
    secrets: Mapping[str, str]
    resources: R
    make: Callable[..., Hosting]
    used: dict[str, Any] | None = field(default=None, init=False)

    @property
    def path(self) -> str:
        """这次飞行的路径身份：它托管的小管家用它作自己的身份。"""

        return f"{self.steward_id}/{self.task_id}"

    async def settings(self) -> Settings:
        """取此刻已提交的配置，记下这次飞行用的是哪一版。

        配置与版本取自同一份快照：分两次读，两次之间的一次 ``configure`` 就会把这一版的配置记成另一版的号。交出的是管家
        登记过的那几项（:attr:`~hypermorph.hosting.hosting.Hosting.settings`），档案记下它们与秘密的末四位。
        """

        state = cast(Mapping[str, Any], (await self.runtime.snapshot(self.steward_id)).to_dict())
        values = {name: state[name] for name in type(self.steward).settings}
        self.used = {"version": state["version"], "settings": {**values, "secrets": dict(state["secrets"])}}
        await self.runtime.submit(self.steward._uses, self.task_id, state["version"])
        return Settings(values=values, secrets=self.secrets, version=state["version"])


@dataclass
class _Line:
    """监督手里的一根线：飞行任务接上以后才有 ``source``；接上之前就被取消的，接上时当场请它停下。"""

    source: SourceTask | None = None
    cancelled: bool = False

    def cancel(self) -> None:
        self.cancelled = True
        if self.source is not None:
            self.source.cancel()


def mask(secrets: Mapping[str, str]) -> dict[str, str]:
    """带秘密的配置在公开状态与档案里的样子：名字与值的末四位。"""

    return {name: "…" + value[-4:] for name, value in secrets.items()}


def failure_text(error: BaseException) -> str:
    """一次失败的可读原因：异常组逐个列出，执行与清理都失败时两份原因都在。"""

    if isinstance(error, BaseExceptionGroup):
        return "；".join(failure_text(child) for child in error.exceptions)
    return f"{type(error).__name__}: {error}"


@asynccontextmanager
async def host[H: Hosting](
    runtime: Runtime,
    request_stop: Callable[[], None],
    *,
    make: Callable[..., H],
    archive: Archive,
    resources: object,
    steward_id: str,
    secrets: Mapping[str, str] | None = None,
    settings: Mapping[str, Any] | None = None,
) -> AsyncIterator[H]:
    """在宿主的 Runtime 里开一位管家：标出上一生没写完的中断，从档案接着编号，开管家对象，起配置跟随与监督。

    这是一个宿主持有的应用（:ref:`宿主持有应用`）。档案与对面的资源都是借来的：开它们的是调用它的应用，``host`` 不开也
    不关（:ref:`手：托管的一半与对面的一半` 与 :ref:`托管：会吐流的东西交给一位管家::开门`）。

    :param runtime: 宿主的 Runtime。
    :param request_stop: 请宿主停下这个应用；管家不自己退场，不用它。
    :param make: 造管家对象的工厂（一个 :class:`~hypermorph.hosting.hosting.Hosting` 子类，或绑好了它多收的参数的
        ``functools.partial``）；以关键字收 ``issued``、``secrets``、``recent``、``records`` 与 ``settings``。
    :param archive: 打开着的档案（:func:`~hypermorph.hosting.archive.open_archive`）。
    :param resources: 对面的资源，原样交给每一次飞行的 :attr:`Hands.resources`。
    :param steward_id: 管家的身份；托管的小管家用路径。
    :param secrets: 带秘密的配置，名字到值；存在手里，发出时交给业务，公开状态与档案只记末四位。
    :param settings: 开门时的公共配置：管家类登记过的名字到值，不给的照字段默认值；之后用 ``configure`` 改。
    :returns: 打开的管家对象。
    :raises ValueError: ``settings`` 里有管家类没登记过的名字。
    """

    secrets = dict(secrets or {})
    await anyio.to_thread.run_sync(partial(archive.interrupt, steward_id, ended=time.time()))
    issued = await anyio.to_thread.run_sync(archive.last_issued, steward_id)
    recent = await anyio.to_thread.run_sync(archive.recent, steward_id, RECENT)
    hosting = make(issued=issued, secrets=mask(secrets), recent=recent, records=archive.records(steward_id), settings=settings)
    limiter = anyio.CapacityLimiter(hosting.concurrency)
    # 任务组开在对象组里面：退出时飞行先收完、写下中断，管家对象才结束。
    async with runtime.object_group() as objects, anyio.create_task_group() as tasks:
        objects.open(steward_id, hosting)
        hands = partial(Hands, runtime, hosting, steward_id, limiter=limiter, archive=archive, secrets=secrets, resources=resources, make=make)
        tasks.start_soon(_follow_concurrency, runtime, steward_id, limiter, name=f"{steward_id}-concurrency")
        await tasks.start(_supervise, runtime, hosting, steward_id, hands, tasks, name=f"{steward_id}-supervisor")
        try:
            yield hosting
        finally:
            tasks.cancel_scope.cancel()


async def _follow_concurrency(runtime: Runtime, steward_id: str, limiter: anyio.CapacityLimiter) -> None:
    # 交过去以后，正在飞的不受影响（调低也不打断它们），排着的按新上限放行。
    async with aclosing(runtime.views(steward_id, lambda state: state["concurrency"])) as values:
        async for concurrency in values:
            limiter.total_tokens = concurrency


@dataclass(frozen=True)
class _Plan:
    """监督从投影里读到的一件：阶段，与起飞要的组、业务、参数。"""

    phase: str
    group: str
    business: str
    params: dict[str, Any]


def _plans(state: Mapping[str, Any]) -> dict[str, _Plan]:
    return {task_id: _Plan(flight["phase"], flight["group"], flight["business"], flight["params"]) for task_id, flight in state["flights"].items()}


async def _supervise(
    runtime: Runtime,
    hosting: Hosting,
    steward_id: str,
    hands: Callable[..., Hands[Any]],
    tasks: TaskGroup,
    *,
    task_status: TaskStatus[None],
) -> None:
    lines: dict[str, _Line] = {}
    take_off = partial(_take_off, runtime, hosting, hands, tasks)
    async with aclosing(runtime.views(steward_id, _plans)) as plans:
        # 观察在第一次读取时才登记：读到第一版再交出管家，交出以后监督已经在看。
        plan = await anext(plans, None)
        task_status.started()
        while plan is not None:
            _converge(plan, lines, take_off)
            plan = await anext(plans, None)


def _converge(plan: Mapping[str, _Plan], lines: dict[str, _Line], take_off: Callable[[str, _Plan], _Line]) -> None:
    """照一版投影收敛手上的线：新出现的起飞，取消中的请它停下，投影里不在了的忘掉（编号不重用，之后不会再出现）。"""

    for task_id, flight in plan.items():
        line = lines.get(task_id)
        if line is None:
            lines[task_id] = take_off(task_id, flight)
        elif flight.phase == "cancelling":
            line.cancel()
    for task_id in [task_id for task_id in lines if task_id not in plan]:
        del lines[task_id]


def _take_off(runtime: Runtime, hosting: Hosting, hands: Callable[..., Hands[Any]], tasks: TaskGroup, task_id: str, flight: _Plan) -> _Line:
    line = _Line()
    if flight.phase == "cancelling":
        # start 与 cancel 在监督读到之前一起提交：不接线，一个请求都不发。
        tasks.start_soon(_never_flew, runtime, hosting, hands(task_id=task_id), flight.group, flight.business, flight.params)
    else:
        tasks.start_soon(_fly, runtime, hosting, hands(task_id=task_id), line, flight.group, flight.business, flight.params)
    return line


def _business(hosting: Hosting, name: str) -> Business[Any]:
    return next(business for business in type(hosting).businesses if business.name == name)


async def _fly(runtime: Runtime, hosting: Hosting, hands: Hands[Any], line: _Line, group: str, business_name: str, params: dict[str, Any]) -> None:
    ending: Ending
    error: str | None = None
    try:
        await anyio.to_thread.run_sync(partial(hands.archive.begin, hands.steward_id, hands.task_id, group=group, business=business_name, params=params, started=time.time()))
        business = _business(hosting, business_name)
        source = business.open(hands, business.input.model_validate(params))
        async with runtime.attach(source, into=partial(hosting._report, hands.task_id)) as attached:
            line.source = attached
            if line.cancelled:
                attached.cancel()
            outcome = await attached.wait()
        # 有人按了取消，线清理成功才是 CANCELLED；取消晚于来源耗尽的，结局照旧是完成。
        ending = "cancelled" if outcome is SourceOutcome.CANCELLED else "completed"
    except BaseException as failure:
        if _host_exit(failure):
            # 管家不在了：这根线已由它的作用域收完；把这一件写成中断再离开，不交回落地。
            with anyio.CancelScope(shield=True):
                await _land(runtime, hosting, hands, "interrupted", None, report=False)
            raise
        if not isinstance(failure, Exception | BaseExceptionGroup):
            raise
        ending, error = "failed", failure_text(failure)
    await _land(runtime, hosting, hands, ending, error, report=True)


def _host_exit(error: BaseException) -> bool:
    # 有人按的取消经 SourceTask.cancel 走，wait 交回 CANCELLED，不抛；飞行任务自己收到的取消只来自应用退出。
    # 它可能与线的失败一起成组交出（:ref:`接线的块收自己的线`），组里有取消就按退出处理。
    cancelled = anyio.get_cancelled_exc_class()
    if isinstance(error, BaseExceptionGroup):
        return error.subgroup(lambda child: isinstance(child, cancelled)) is not None
    return isinstance(error, cancelled)


async def _land(runtime: Runtime, hosting: Hosting, hands: Hands[Any], ending: Ending, error: str | None, *, report: bool) -> None:
    """先写档案，再交回落地：死在两步之间，留下的是“档案里落了地、状态里还在飞”，这一生结束时它随之消失。"""

    flight = cast(Mapping[str, Any], (await runtime.snapshot(hands.steward_id)).to_dict())["flights"].get(hands.task_id) or {}
    used = hands.used or {}
    await anyio.to_thread.run_sync(
        partial(
            hands.archive.land,
            hands.steward_id,
            hands.task_id,
            ending=ending,
            streams=flight.get("streams", {}),
            latest=flight.get("latest"),
            log=list(flight.get("log", [])),
            now=flight.get("now"),
            version=used.get("version"),
            settings=used.get("settings"),
            error=error,
            ended=time.time(),
        )
    )
    if report:
        await runtime.submit(hosting._landed, hands.task_id, ending, error)


async def _never_flew(runtime: Runtime, hosting: Hosting, hands: Hands[Any], group: str, business: str, params: dict[str, Any]) -> None:
    await anyio.to_thread.run_sync(partial(hands.archive.begin, hands.steward_id, hands.task_id, group=group, business=business, params=params, started=time.time()))
    await _land(runtime, hosting, hands, "cancelled", None, report=True)
