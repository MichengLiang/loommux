"""长期宿主以一个任务进入、使用并退出 Runtime 与 PythonClient。

IPython 的单元格任务会结束，资源使用期间却延续到后续单元格。Workbench
因此使用 AnyIO 的 start_blocking_portal 建立独立 asyncio 线程，再由其中
一个 HostTask 持有所有异步作用域。调用者可以使用 asyncio 或 Trio；
运行上下文变化由 Bridge 承担，不把 TaskGroup 的作用域悬挂在单元格中。

应用在宿主里活着，与服务进程里由 RuntimeServer 持有的应用是同一种（:ref:`宿主持有应用`）：
宿主任务组为每个应用起一个子任务，进入与退出它的上下文都在那里完成。

关闭请求唤醒 HostTask；持有的应用还没交出值时，关闭请求取消它的进入，与 RuntimeServer
停止时相同：不取消，关闭就在等一个永远不来的 ``yield``。HostTask 先等每一次进入交接完——被取消的
做完清理，调用方已经走开的由宿主接手——再按交出值的反序退出宿主名单上的应用：这时 Runtime 与观察
还开着，应用可以提交自己的最后状态，
与 RuntimeServer 先等应用收尾再结束 Runtime 的顺序相同——再收束 Runtime 并发布最终状态，
排空网络，最后退出客户端与任务组。几个应用可以同时进入，一个卡在进入阶段的应用不挡别的
进入与服务。一个独立的关闭线程等待宿主结果并结束 portal；取消关闭等待不会取消这份已经
开始的资源收束。

``Workbench.connect`` 的宿主只进入远程客户端：远程 PythonClient 同样必须在
进入它的任务里退出，而单元格各是不同的任务。连接不拥有 Runtime，线程、桥接
与关闭沿用同一套机制（见 :ref:`连接运行中的服务 <远程客户端也交给宿主>`）。
连接池也在宿主的事件循环里建立：调用方给的是建立它的函数，不是建好的连接池，
否则连接池会在宿主的循环上用、却要在单元格的循环里关。

连接的宿主同样托管应用，只是客户端一侧的应用（:data:`~hypermorph.applications.ClientApplication`）：
应用收到的是宿主手里的远程客户端。管应用的那一半——进入、宿主名单、局部关闭、关闭时先取消还在进入的、
再按交出值的反序退出——两个宿主共用 :class:`_HostBase`，差别只在交给应用的第一个参数。连接关闭时先退出
托管的应用，再退出客户端与连接池，应用退出时最后的命令照样送得出去。

宿主解释器正常退出（脚本跑完、ipykernel 收到关机请求、交互式 IPython 退出）时没人调 ``aclose``，还开着的宿主照样
走 ``aclose`` 那条收束路（:ref:`IPython 的长期主人` 里宿主解释器正常退出的那一段）：收束接在 ``atexit`` 上，第一个宿主建起来
时登记一次。
"""

from __future__ import annotations

import atexit
import itertools
import logging
import weakref
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from contextlib import AsyncExitStack, ExitStack
from dataclasses import dataclass, field
from functools import partial
from threading import Thread
from typing import TYPE_CHECKING, Any, Self

import anyio
from anyio.from_thread import BlockingPortal, start_blocking_portal

from hypermorph.applications import Application, ClientApplication, HostedApplication
from hypermorph.clients import PythonClient
from hypermorph.clients.local import LocalTransport
from hypermorph.objects.live import LiveObject
from hypermorph.runtime import Runtime

from .application import WorkbenchApplication, entry_failed_after_caller_left, hosted_in_workbench
from .bridge import Bridge, wait_future
from .client import WorkbenchClient
from .transport import WorkbenchTransport

if TYPE_CHECKING:
    import httpx
    from starlette.types import ASGIApp

    from hypermorph.clients.transport import ClientTransport

    from .service import WorkbenchService

logger = logging.getLogger(__name__)

# 开着的宿主，键是开启的先后：解释器退出时按开启的反序收。弱引用：登记不延长宿主的寿命，回收了的自己离开。
_open_hosts: weakref.WeakValueDictionary[int, _Hosted[Any]] = weakref.WeakValueDictionary()
_opened = itertools.count()
_registered_at_exit = False


def _close_open_hosts_at_exit() -> None:
    """解释器正常退出时，还开着的宿主走 ``aclose`` 那条收束路，按开启的反序。

    接在 ``atexit`` 上：解释器退出时先等非守护线程、再跑 ``atexit``，宿主线程（portal 的守护线程）那时还活着；
    ``atexit`` 后登记的先跑，第一个宿主建起来时 IPython 已经登记了清空命名空间那一步，这里于是排在宿主对象被
    回收之前，宿主被谁引用、在不在引用环里都一样收。
    """

    for _, hosted in sorted(_open_hosts.items(), reverse=True):
        hosted._close_at_exit()


@dataclass(kw_only=True)
class _HostBase:
    """宿主任务持有的客户端、任务组、托管的应用与关闭信号；关闭请求只唤醒宿主任务。"""

    client: PythonClient
    # client 用的那份传输：单元格一侧的命令经桥接直接交给它，不经 client 再署一次名。关它的仍是 client。
    transport: ClientTransport
    tasks: anyio.abc.TaskGroup
    stop: anyio.Event = field(default_factory=anyio.Event)
    closing: bool = False
    # 宿主名单：关闭只按它退出。一个应用进名单只有一处——它的 enter 交接时。
    applications: list[HostedApplication[Any]] = field(default_factory=list)
    # 还在交接的进入，各带“交接完”事件。关闭取消其中还没交出值的，再等每一次交接完：进入失败的结果恰好交付
    # 一次（交给还在等的调用方，或随名单交给关闭），不靠宿主循环先唤醒谁。
    entering: dict[HostedApplication[Any], anyio.Event] = field(default_factory=dict)

    def request_close(self) -> None:
        # 与 RuntimeServer.request_shutdown 同一句：只取消还没交出值的进入；交出了值的应用由关闭正常停下。
        for hosted in self.entering:
            if not hosted.entered:
                hosted.cancel()
        self.closing = True
        self.stop.set()

    def given_to_applications(self) -> object:
        """交给托管的应用的第一个参数：连接的宿主交出客户端，工作台交出 Runtime。"""

        return self.client

    async def enter[T](self, application: Application[T] | ClientApplication[T]) -> HostedApplication[T]:
        # 检查 closing、登记与起子任务之间没有 await：在宿主的事件循环里它们是一步，关闭要么在它之前（于是拒绝），
        # 要么在它之后（request_close 看得到它）。所以工作台不为它取 resources_lock：进入之间互相排队不是哪条合同要的，
        # 握着锁等应用交出值，一个卡在进入阶段的应用就挡住同一工作台别的进入与服务。对象身份由 Runtime.open 保证。
        if self.closing:
            raise RuntimeError(f"{self.owner} is closed")
        hosted = hosted_in_workbench(application)
        handed_over = anyio.Event()
        self.entering[hosted] = handed_over
        self.tasks.start_soon(hosted.run, self.given_to_applications(), name="hypermorph-workbench-application")
        try:
            try:
                await hosted.started.wait()
            except anyio.get_cancelled_exc_class():
                # 桥接取消了这次调用：单元格里的调用方不等了。与 Runtime.invoke 宿主一侧认领结果同一个形状——
                # 宿主的等待被取消，就是调用方离开。进入仍完成交接，此后它归宿主，不论成败。
                with anyio.CancelScope(shield=True):
                    await hosted.started.wait()
                del self.entering[hosted]
                if not hosted.entered and hosted.failure is not None and not self.closing:
                    # 关闭中不写：关闭随即交付它。
                    entry_failed_after_caller_left(hosted.application, hosted.failure.error)
                if hosted.entered or hosted.failure is not None:
                    self.applications.append(hosted)
                raise
            # 移出 entering 与放进 applications 之间没有 await：一个应用任何时刻只在其中一处。
            del self.entering[hosted]
            if not hosted.entered:
                # 调用方还在等：进入失败交给它，宿主名单不保留它。
                if hosted.failure is not None:
                    hosted.failure.deliver()
                raise _EndedBeforeEnteringError("application ended before entering")
            self.applications.append(hosted)
            return hosted
        finally:
            handed_over.set()

    async def release(self, hosted: HostedApplication[Any]) -> None:
        """局部关闭一个应用；结果交给调用者，宿主关闭不再重复交付。"""

        try:
            await hosted.close()
        finally:
            if hosted in self.applications:
                self.applications.remove(hosted)

    async def close_applications(self) -> list[BaseException]:
        # 先等每一次进入交接完，这时 Runtime 还开着：调用方还在等的，结果归它；走开了的，已由 enter 放进名单。
        # 名单于是只在一处，按交出值的反序退出。
        for handed_over in [*self.entering.values()]:
            await handed_over.wait()
        errors: list[BaseException] = []
        # 局部关闭可能同时从名单里移除自己，遍历关闭开始时的副本。
        for hosted in reversed([*self.applications]):
            try:
                await hosted.close()
            except BaseException as error:
                errors.append(error)
        self.applications.clear()
        return errors

    @property
    def owner(self) -> str:
        return "WorkbenchConnection"


class _EndedBeforeEnteringError(RuntimeError):
    """应用没有失败、也没交出值就结束了（关闭取消了它的进入，或它在进入时请求了停止）：只是告诉还在等的调用方，不是应用的失败。"""


@dataclass(kw_only=True)
class HostState(_HostBase):
    runtime: Runtime
    # 建立服务与宿主关闭互斥：资源要么在关闭开始前交给宿主，要么被关闭拒绝。serve 在检查 closing 与把服务交给
    # 宿主之间要 await 网络启动，所以要这把锁；enter 的检查与登记之间没有 await，不需要它（见 enter）。
    resources_lock: anyio.Lock = field(default_factory=anyio.Lock)
    service: WorkbenchService | None = None

    def given_to_applications(self) -> object:
        return self.runtime

    @property
    def owner(self) -> str:
        return "Workbench"

    async def serve(self, port: int, app: Callable[[Runtime], ASGIApp] | None) -> WorkbenchService:
        from .service import WorkbenchService

        async with self.resources_lock:
            if self.closing:
                raise RuntimeError("Workbench is closed")
            if self.service is not None:
                raise RuntimeError("Workbench can serve only once")
            # 一旦开始建立网络，宿主必须取得服务凭据。调用者取消等待时，
            # 启动仍完成交接；关闭等待同一把锁，随后收束这份确定的资源。
            with anyio.CancelScope(shield=True):
                self.service = await WorkbenchService.start(self.runtime, self.tasks, port=port, app=app)
            assert self.service is not None
            return self.service


async def _host(*, task_status: anyio.abc.TaskStatus[HostState]) -> None:
    async with Runtime() as runtime, PythonClient(transport := LocalTransport(runtime)) as client:
        async with anyio.create_task_group() as tasks:
            state = HostState(client=client, transport=transport, runtime=runtime, tasks=tasks)
            task_status.started(state)
            await state.stop.wait()
            # Runtime 终态必须先于网络排空；否则活动 SSE 连接会一直等待
            # Runtime，而服务器又等待 SSE 连接结束。
            async with state.resources_lock:
                errors = await state.close_applications()
                for finish in (
                    runtime.aclose,
                    *([state.service._close_with_host] if state.service is not None else []),
                    client.aclose,
                ):
                    try:
                        await finish()
                    except BaseException as error:
                        errors.append(error)
            if errors:
                raise BaseExceptionGroup("Workbench host cleanup failures", errors)


async def _connection_host(
    base_url: str,
    http: Callable[[], httpx.AsyncClient] | None,
    caller: str | None,
    *,
    task_status: anyio.abc.TaskStatus[_HostBase],
) -> None:
    # 网络依赖到连接时才导入：只在本地开工作台的人不为它付钱。
    from hypermorph.http.client import HttpTransport

    async with AsyncExitStack() as owned:
        # 宿主建立的连接池归宿主：以注入的方式交给客户端，客户端收束以后由这里关闭。
        pool = None if http is None else await owned.enter_async_context(http())
        # 署名是这条连接的事实：托管的应用拿到的就是这个客户端，它按的命令也要带上。单元格一侧的命令由
        # WorkbenchClient 带着同一个署名建好，经桥接直接交给这个客户端的传输，不经它再署一次名。
        async with PythonClient(transport := HttpTransport(base_url, client=pool), caller=caller) as client:
            errors: list[BaseException] = []
            async with anyio.create_task_group() as tasks:
                state = _HostBase(client=client, transport=transport, tasks=tasks)
                task_status.started(state)
                await state.stop.wait()
                # 托管的应用先于客户端退出：它们退出时最后的命令（例如说一声离开）照样送得出去。
                errors = await state.close_applications()
            if errors:
                raise BaseExceptionGroup("WorkbenchConnection host cleanup failures", errors)


type _Launched = tuple[ExitStack, BlockingPortal, Any, Future[None]]


def _start(host: Callable[..., Awaitable[None]]) -> _Launched:
    resources = ExitStack()
    try:
        portal = resources.enter_context(start_blocking_portal(name="hypermorph-workbench"))
        future, state = portal.start_task(host, name="hypermorph-workbench-host")
        return resources, portal, state, future
    except BaseException:
        resources.close()
        raise


async def _launch(host: Callable[..., Awaitable[None]]) -> _Launched:
    """启动交接屏蔽取消，避免线程已经建立资源、调用方却未取得宿主句柄。

    调用前已有取消在建立资源之前传播。
    """

    await anyio.lowlevel.checkpoint_if_cancelled()
    return await anyio.to_thread.run_sync(_start, host)


class _Hosted[S: _HostBase]:
    """宿主线程里的客户端：单元格经桥接使用它，关闭交给独立线程等待收束。"""

    def __init__(
        self,
        resources: ExitStack,
        portal: BlockingPortal,
        state: S,
        host_result: Future[None],
        *,
        caller: str | None = None,
    ) -> None:
        self._resources = resources
        self._state = state
        self._host_result = host_result
        self._bridge = Bridge(portal)
        # 调用者属于单元格这一侧的客户端：命令在这里带上它，再经桥接原样交给宿主的传输。
        self.client = WorkbenchClient(WorkbenchTransport(self._bridge, state.client, state.transport), caller=caller)
        self._close_result: Future[None] | None = None
        global _registered_at_exit
        _open_hosts[next(_opened)] = self
        if not _registered_at_exit:
            # 第一个宿主建起来时才登记：那时 IPython 清空命名空间的那一步一定已经登记过，这一步排在它前面跑。
            atexit.register(_close_open_hosts_at_exit)
            _registered_at_exit = True

    def _ensure_open(self) -> None:
        if self._close_result is not None or self._state.closing or self._host_result.done():
            raise RuntimeError(f"{type(self).__name__} is closed")

    async def aclose(self) -> None:
        """请求并等待共享收束；并发、重复及被取消的等待共享同一结果。"""

        result = self._close_result
        if result is None:
            result = self._begin_close()
            Thread(
                target=self._finish_close,
                args=(result,),
                name="hypermorph-workbench-close",
            ).start()
        await wait_future(result)

    def _begin_close(self) -> Future[None]:
        result: Future[None] = Future()
        self._close_result = result
        self.client._closed = True
        return result

    def _close_at_exit(self) -> None:
        """解释器退出时的收束：与 ``aclose`` 同一条路，同步等它的结果。

        还没关的在这个线程里直接收：解释器收尾时不再起新线程。正在关的等那一份结果。等待不设时限，与 ``aclose``
        一样：收不完的应用是它自己的缺陷，人可以按 Ctrl-C 打断，ipykernel 由 kernel 管理器到点结束。这时没有调用方，
        收束的失败以 ERROR 写下。
        """

        result = self._close_result
        if result is None:
            result = self._begin_close()
            self._finish_close(result)
        try:
            result.result()
        except KeyboardInterrupt:
            raise
        except BaseException as error:
            logger.error("%s failed while closing at interpreter exit", type(self).__name__, exc_info=error)

    def _finish_close(self, result: Future[None]) -> None:
        errors: list[BaseException] = []
        try:
            if not self._host_result.done():
                self._bridge.portal.call(self._state.request_close)
            self._host_result.result()
        except BaseException as error:
            errors.append(error)
        finally:
            self._bridge.closed = True
            try:
                self._resources.close()
            except BaseException as error:
                errors.append(error)
        # portal 已经停下，宿主一侧不会再算出结果；此后才到的由 Bridge 当场写下。
        errors.extend(self._bridge.take_unclaimed())
        if errors:
            result.set_exception(BaseExceptionGroup("Workbench cleanup failures", errors))
        else:
            result.set_result(None)

    async def __aenter__(self) -> Self:
        self._ensure_open()
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            with anyio.CancelScope(shield=True):
                await self.aclose()
        except BaseException as cleanup:
            if isinstance(exc, BaseException):
                raise BaseExceptionGroup("Workbench body and cleanup failures", [exc, cleanup]) from None
            raise

    async def _enter[T](self, application: Application[T] | ClientApplication[T]) -> WorkbenchApplication[T]:
        self._ensure_open()

        def caller_left(error: BaseException) -> None:
            # 走开了的进入归宿主：应用的进入失败与调用方取消时宿主一侧走的路一样，当场写下、由关闭交付一次。
            # 关闭取消了进入、应用自己没有失败时，没有原因要交。
            if isinstance(error, _EndedBeforeEnteringError):
                return
            # 关闭中不写：关闭随即交付它，与宿主一侧那条路相同（closing 只会由假变真，跨线程读它足够）。
            if self._bridge.keep_for_close(error) and not self._state.closing:
                entry_failed_after_caller_left(application, error)

        hosted = await self._bridge.call(partial(self._state.enter, application), unclaimed=caller_left)
        return WorkbenchApplication(self._bridge, self._state, hosted)


class Workbench(_Hosted[HostState]):
    """跨单元格的 Python 对象环境，拥有 Runtime、客户端及可选服务。"""

    @classmethod
    async def start(cls, *, caller: str | None = None) -> Workbench:
        """建立宿主；返回时 Runtime 和客户端均已进入。

        :param caller: 在这个工作台里按命令的是谁，见 :class:`~hypermorph.clients.PythonClient`。
        """

        return cls(*await _launch(_host), caller=caller)

    @classmethod
    async def connect(
        cls,
        base_url: str,
        *,
        caller: str | None = None,
        http: Callable[[], httpx.AsyncClient] | None = None,
    ) -> WorkbenchConnection:
        """连接运行中的服务；返回时远程客户端已经进入，可以跨单元格使用。

        对象归服务所有，连接没有 ``open`` 与 ``serve``，见 :ref:`连接运行中的服务 <远程客户端也交给宿主>`。

        :param base_url: 服务地址，例如 ``http://127.0.0.1:8770``。
        :param caller: 这条连接背后是谁，见 :class:`~hypermorph.clients.PythonClient`。
        :param http: 建立 HTTPX 连接池的函数，例如 ``lambda: httpx.AsyncClient(trust_env=False)``：
            不读环境里的代理，局域网里的服务就不会被送进代理。宿主在自己的事件循环里调用它，
            连接池归宿主，关闭连接时一起关闭。省略时由客户端按 HTTPX 的默认设置自己建立。
        """

        return WorkbenchConnection(*await _launch(partial(_connection_host, base_url, http, caller)), caller=caller)

    def open(self, object_id: str, instance: LiveObject) -> None:
        """将确切实例同步交给 Runtime；身份错误在这次调用交付。"""

        self._ensure_open()
        self._bridge.call_sync(partial(self._state.runtime.open, object_id, instance))

    async def enter[T](self, application: Application[T]) -> WorkbenchApplication[T]:
        """由宿主进入一个应用的上下文，应用随宿主活着，直到局部关闭或宿主关闭。

        应用在服务进程里由 RuntimeServer 持有；在 IPython 里由这里进入。它接收宿主的
        Runtime，打开对象、接上来源或建立外部会话，以 ``yield`` 交出值；这些作用域
        由宿主的同一个任务进入与退出，因此可以跨单元格存活。几个应用可以同时进入，一个卡在
        进入阶段的应用不挡别的进入与服务。宿主关闭时，还没交出值的应用被取消进入，仍在运行的
        应用按交出值的反序先退出，此时 Runtime 与观察还开着。

        宿主把 ``request_stop`` 交给应用：应用调用它，只结束它自己（见 :ref:`有意退场`）。

        :param application: 接收 Runtime 与 ``request_stop``、返回异步上下文管理器的可调用对象，例如
            ``contextlib.asynccontextmanager`` 装饰的函数或绑定了配置的 ``partial``。
        :returns: 应用句柄；``value`` 是上下文交出的值，``aclose()`` 只结束这一个应用。
        :raises RuntimeError: 宿主已经关闭。

        进入应用上下文时的异常在这次调用交付；运行期间的失败由 ``aclose()`` 或
        宿主关闭交付，失败当时宿主以 ERROR 写进 ``hypermorph.workbench.application`` 的 logger。
        调用方取消等待时，进入仍完成交接，此后归宿主，不论成败：进入失败同样当场写下、由宿主关闭交付。
        """

        return await self._enter(application)

    async def serve(self, *, port: int = 8767, app: Callable[[Runtime], ASGIApp] | None = None) -> WorkbenchService:
        """公开已有对象并等待服务可连接；port=0 由系统分配端口。

        :param app: 收宿主的 Runtime、交回 ASGI 应用的可调用对象，例如应用自己装配了页面与路由的 ``create_app``；
            省略时是检查器应用 ``create_app(runtime, inspector=True)``。
        """

        self._ensure_open()
        service = await self._bridge.call_with(self._state.serve, port, app)
        service._bridge = self._bridge
        return service


class WorkbenchConnection(_Hosted[_HostBase]):
    """跨单元格的远程客户端；关闭只结束这条连接，服务与它的对象继续运行。"""

    async def enter[T](self, application: ClientApplication[T]) -> WorkbenchApplication[T]:
        """由连接的宿主托管一个客户端一侧的应用，它随连接活着，直到局部关闭或连接关闭。

        与 :meth:`Workbench.enter` 是同一份合同，只是应用收到的第一个参数是这条连接的客户端（宿主一侧那个
        远程 :class:`~hypermorph.clients.PythonClient`），不是 Runtime：连接不拥有 Runtime，它的应用住在参与者这一侧，
        例如隔一会儿替人报一声的循环。它的任务组、客户端会话这类作用域由宿主的同一个任务进入与退出，因此可以
        跨单元格存活。几个应用可以同时进入；应用调用 ``request_stop`` 只结束它自己；运行期间的失败当场以 ERROR
        写进 ``hypermorph.workbench.application`` 的 logger，由 ``aclose()`` 或连接关闭交付。

        连接关闭时，还没交出值的应用被取消进入，仍在运行的按交出值的反序先退出，此时客户端还开着：应用退出时
        最后的命令（例如说一声离开）照样送得出去；随后才退出客户端与连接池。

        :param application: 接收客户端与 ``request_stop``、返回异步上下文管理器的可调用对象
            （:data:`~hypermorph.applications.ClientApplication`）。
        :returns: 应用句柄；``value`` 是上下文交出的值，``aclose()`` 只结束这一个应用。
        :raises RuntimeError: 连接已经关闭。
        """

        return await self._enter(application)
