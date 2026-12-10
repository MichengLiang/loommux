"""AnyIO 持有应用与网络任务，Anycorn 承接网络：asyncio 与 trio 是同一个入口。

# 实际应用与网络宿主的生命周期

HTTP 观察会持续等待 Runtime 的后续状态。若网络宿主先等待连接结束，应用却
在连接排空后的 lifespan 退出中才关闭 Runtime，两者就会互等。因此宿主独立
建立实际应用的 lifespan，再把已经建立的应用交给网络服务：

.. code-block:: text

   实际应用
       → ApplicationLifespan：应用任务的启动取消作用域
       → LifespanManager：一次实际应用生命周期与后台完成
       → manager.app：带有 lifespan state 的请求入口
       → 外层 Starlette：网络就绪通知与请求挂载
       → Anycorn：监听与网络排空

LifespanManager 在网络启动之前完成实际应用启动，运行任务持有该上下文直到
网络结束。外层 Starlette 的 ``ready()`` 只记下网络宿主已经启动（此后的停止不再是启动阶段的停止）；
它处理网络宿主的 lifespan，请求通过 Mount 进入 ``manager.app``，实际应用
的业务 lifespan 已由 Manager 持有。

等宿主可以服务的人（测试、基准、工作台、拉起服务的进程）要一个可以等待的时刻，而不是各自轮询一个标记、
或反复发请求去探。AnyIO 的 ``TaskGroup.start`` 与 ``task_status`` 就是“起一个任务，等它说可以了”的公共写法：
:meth:`RuntimeServer.serve` 在宿主持有的应用已经进入、两份 lifespan 都已启动、监听 socket 已经 listen 时报告
就绪。这一刻由 Anycorn 自己的 ``task_status`` 给出：它在网络宿主的 lifespan 启动、取得监听 socket 并 listen 以后
报告，此后连上来的连接排在监听队列里，等它开始接受时得到回答。只报告 bind 成功不够：应用随后进入失败时，排在
监听队列里的客户端只拿到一个说不清原因的连接错误。也不靠 ``Running on`` 那一行日志，它的措辞属于 Anycorn。

停止请求先等应用收尾（``wind_down``），再通过 ``shutdown_trigger`` 收束
Runtime，让观察发布最终状态并结束 SSE；Runtime 此后仍在接纳工作时（外部持有），
由传输结束它承载的请求。Anycorn 随后排空连接，Manager 最后
等待实际应用退出。Runtime 上下文的拥有者由
:class:`hypermorph.http.server.RuntimeServer` 的 ``runtime_owner`` 参数固定。

接上来源、打开对象的装配是一个应用（:ref:`宿主持有应用`），交给 ``application`` 参数，由宿主
持有：Runtime 进入以后、网络开始之前，宿主的子任务进入它；停止时收尾之后先退出它，再收束 Runtime。
应用退出时 Runtime 与观察还开着，它最后的提交与结束对象，观察者在连接结束之前看得到。应用若由
lifespan 进入，退出就排在网络排空之后，那时 Runtime 已经结束，提交与 ``close_object`` 都被拒绝。
Workbench 持有应用用的是同一个顺序。两种 ``runtime_owner`` 下顺序相同：拥有者只决定 Runtime
的上下文由这台宿主进入并退出，还是由外部宿主进入并退出。

``runtime_owner`` 为 ``server`` 时，宿主先进入 Runtime，再进入 ASGI 应用的 lifespan，lifespan 里也能
接上来源；上下文在 lifespan 退出以后才退出，Runtime 本身早已由触发器收束。

应用收尾需要一个“已经决定停止、Runtime 与观察仍然开着”的时刻：例如把进行中的
工作以“中断”结束并写下记录，这些提交要经过 Runtime，观察者也应当在连接结束前
看到它们。lifespan 的退出给不了这个时刻，它在网络排空之后才发生，而网络排空要
等 SSE 结束、SSE 要等 Runtime 关闭。所以收尾放在关闭触发器里、收束 Runtime
之前。收尾期间的第二次停止请求取消收尾，进程照常收束：收尾等着的外部工作
卡住时，操作者再按一次 Ctrl+C 就能离开。持有的应用的退出同样如此：第二次停止请求
取消它，应用里被屏蔽的清理照常完成。

``runtime_owner`` 为 ``external`` 时，触发器不收束 Runtime：它借来，比网络活得久（工作台局部停止服务
以后 Runtime 仍可用）。它承载的观察因此不会自己结束——SSE 等的是 Runtime 的下一帧或关闭——而网络
排空要等这些连接结束。Anycorn（与 Hypercorn、uvicorn 一样）停止时只是不再接受新连接，``http.disconnect``
只在客户端真断开时才送，没有人告诉应用传输要关了；在途的请求留到 ``graceful_timeout``（默认 3 秒）由它取消，
客户端读到的是被切断的响应，不是一次干净的结束。所以触发器在 Runtime 那一步之后看
:attr:`Runtime.accepting <hypermorph.runtime.Runtime.accepting>`：仍在接纳工作，就由传输结束它承载的
请求——它们的 ``receive`` 交出 ``http.disconnect``，应用走本来的断开路径（观察注销、生成器退出），
半截的流式响应补上结束块。客户端读到的是没有终止事件的干净 EOF：传输结束了，对象与 Runtime 都还在，
送 ``closed`` 或 ``ended`` 会是假话（:ref:`HTTP 对象协议`）。框架在这条断开路径上的收尾可能失败：FastAPI 的
SSE 先关掉内部的流、再取消往里送 keepalive 的任务，那个任务正阻塞在发送里时抛 ``BrokenResourceError``
（https://github.com/fastapi/fastapi/discussions/15725），异常越过结束块，客户端读到的是被切断的响应，宿主日志里多一条 ERROR。请求已经由这里结束、
失败又只有这一种时，当作应用因断开而返回，照样补上结束块：干净的 EOF 由这里守住。由传输结束请求，这条规则
不按所有权分：Runtime 已经开始关闭时
——这台宿主收束了它，或外部拥有者先关了它（工作台整体关闭）——观察正带着最终 Snapshot 与
``closed``/``ended`` 收尾，结束传输会把那几帧切掉。信号走 ASGI 自己的说法，跨 ``Mount`` 照样到达：
``create_app`` 挂在别人宿主的子路径下、宿主里还有别的长流时，它们一起结束。已知边界：Runtime 正在
关闭的同时局部停止（读 ``accepting`` 的那一刻它还为真），最终帧可能被切掉，客户端看到的是连接丢失
而不是 ``ended``——后果是诚实的。

宿主里还可能有不归 Runtime 管的长连接，例如 MCP 的 GET 长流（sse-starlette 的
``EventSourceResponse``）。它不随网络排空结束，只从 uvicorn 得知停止：钩住 ``Server.handle_exit``，
或从信号处理器找到 uvicorn 的 ``Server`` 轮询它的 ``should_exit``。在 Anycorn 上没有人通知它，网络排空等它结束，
它又等一个不会来的停止，直到 ``graceful_timeout`` 到点被取消：停止不会永远挂住，但这条流是被切断的，客户端读到
截断的响应，它的生成器收到取消。外部持有的 Runtime 仍在接纳工作时，它们随传输一起结束（见上一段）；
``server`` 所有权下 Runtime 已在触发器里收束，传输不去结束请求，这些连接仍要靠收尾。收尾正是“已经
决定停止”的时刻，在这里让这些连接干净地结束：

.. code-block:: python

   from sse_starlette.sse import AppStatus

   async def wind_down() -> None:
       AppStatus.should_exit = True

``AppStatus.should_exit`` 是进程全局的：同一进程里先后服务两次（例如测试）时，下一次
服务之前把它复位为 ``False``。Hypermorph 自己的观察不需要这一步，它们随 Runtime 收束而结束。
经 ``hypermorph.mcp`` 投影的 MCP 服务器（:ref:`MCP 投影`）也不需要：它的会话管理住在 ``serving`` 里，由持有的应用在收尾之后、
Runtime 收束之前退出，会话管理器退出时结束各个会话与它们的长流（``tests/mcp/test_serving.py``）。上面这一步写给
自己把 MCP 服务器挂进来、会话管理放在 ASGI lifespan 里的应用：lifespan 的退出排在网络排空之后。

启动阶段的停止与运行阶段的停止分别交给应用取消作用域和网络触发器，启动
交接的直接依据见 :class:`~hypermorph.http.lifespan.ApplicationLifespan`。启动阶段的停止不调用
收尾：应用还没有启动起来。持有的应用还在进入时，停止取消它的进入，宿主不开始服务。

应用也可能自己先结束：它持有的任务组因为后台任务失败而取消，应用随之退场——lifespan 里的应用
见 :class:`~hypermorph.http.lifespan.ApplicationLifespan`，持有的应用同样如此。这时没有人请求停止，网络却还开着，请求会打到
已经退场的应用上，原因要等到很久以后的停止才交付。持有的应用与 lifespan 里的应用是同一项服务的
两部分，任何一部分退场，这项服务都不完整了，宿主因此把退场当作停止的开始：当场以 ERROR 记下原因
与调用栈，让服务进程的终端立刻看见；退场者自己的退出已经结束，其余照第一次停止请求进行——收尾照常
运行（宿主里不归 Runtime 管的长流正靠它结束，跳过它，网络排空就一直等下去），还活着的另一部分照常
走完退出；随后收束 Runtime 与网络，``serve()`` 交付这份原因。停止已经开始，此后的第一次停止请求就是
“再次请求”：收尾或应用的退出卡住时，再按一次 Ctrl+C 就能离开。没有失败地退场时，原因是
:class:`ApplicationEndedError`（lifespan 里的应用是阶段为 ``serving`` 的
:class:`~hypermorph.http.lifespan.LifespanFailureError`）。lifespan 里的应用把原因交给宿主以后，
要等宿主收束完才结束：原因若经 LifespanManager 抛出，trio 上它的后台 nursery 会取消正在进行的收束。
所以这份原因由宿主自己交付，两种后端上同形：交付的组里只有原因，没有取消。宿主只写日志记录，
由进程入口决定日志怎样输出。

宿主分不出一次没有失败的结束是有意的还是意外的，当作意外报出来更安全；有意的那一半由应用自己说出来：
持有的应用调用宿主交给它的 ``request_stop``（:ref:`宿主持有应用` 的“有意退场”），宿主把它当作
第一次停止请求——收尾（这时应用、Runtime 与观察都开着）、退出应用、收束 Runtime、排空网络，``serve()``
正常返回，不写日志：外部的停止请求也不写，退场的原因属于应用。它从不算作再次请求，不取消收尾。
进入期间请求，就是启动阶段的停止：取消进入，从没就绪。请求过停止的应用随后没有失败地结束，不再是
:class:`ApplicationEndedError`。lifespan 里的应用没有这项能力：ASGI lifespan 协议里没有“请宿主停下我”
的消息，要有意退场的装配放进 ``application``。
"""

from __future__ import annotations

import logging
import signal
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Literal, cast

import anycorn
import anyio
from anycorn.config import Config
from anycorn.typing import ASGIFramework
from asgi_lifespan import LifespanManager
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from hypermorph.applications import Application, HostedApplication
from hypermorph.runtime import Runtime

from .lifespan import ApplicationLifespan, _EndedWhileServing, _StartupCancelled
from .listeners import ListenerConfig

logger = logging.getLogger(__name__)


class ApplicationEndedError(RuntimeError):
    """宿主持有的应用在服务期间既没请宿主停下它（``request_stop``）、也没有失败，就在宿主请求停止之前结束了。"""


class _Responses:
    """服务器承载的 HTTP 请求；``end()`` 以后由传输结束它们。

    结束的方式是 ASGI 自己的说法：请求的 ``receive`` 交出 ``http.disconnect``，应用看来就是连接
    要走了，走它本来的断开路径（观察注销、生成器退出）。Anycorn（与 Hypercorn、uvicorn 一样）停止时不送这条
    消息，只有客户端真断开时才送，所以不归 Runtime 收束的长流会一直开着，到 ``graceful_timeout`` 才被切断。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._open: set[anyio.Event] = set()
        self._ended = False

    def end(self) -> None:
        self._ended = True
        for ended in tuple(self._open):
            ended.set()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        ended = anyio.Event()
        if self._ended:
            ended.set()
        self._open.add(ended)
        started = complete = False

        async def receive_until_ended() -> Message:
            if ended.is_set():
                return {"type": "http.disconnect"}
            received: Message | None = None
            async with anyio.create_task_group() as tasks:

                async def take() -> None:
                    nonlocal received
                    received = await receive()
                    tasks.cancel_scope.cancel()

                tasks.start_soon(take)
                await ended.wait()
                tasks.cancel_scope.cancel()
            # 结束与真实消息同时到达时，先交出已经到手的那一条。
            return received if received is not None else {"type": "http.disconnect"}

        async def tracked_send(message: Message) -> None:
            nonlocal started, complete
            if message["type"] == "http.response.start":
                started = True
            elif message["type"] == "http.response.body" and not message.get("more_body", False):
                complete = True
            await send(message)

        try:
            await _until_disconnected(self.app, scope, receive_until_ended, tracked_send, ended)
        finally:
            self._open.discard(ended)
        # 应用因断开而返回时，流式响应停在半截：不补结束块，客户端读到的是被切断的响应
        # （chunked 读不完），而这里要交给它的是干净的 EOF。客户端真断开时没有人可补。
        if ended.is_set() and started and not complete:
            await send({"type": "http.response.body", "body": b"", "more_body": False})


async def _until_disconnected(app: ASGIApp, scope: Scope, receive: Receive, send: Send, ended: anyio.Event) -> None:
    try:
        await app(scope, receive, send)
    except BaseException as error:
        # FastAPI 的 SSE 在断开路径上收尾时，先关接收端、再取消 keepalive 任务；那个任务正阻塞在发送里，就抛
        # BrokenResourceError（https://github.com/fastapi/fastapi/discussions/15725，0.165.2 仍未修）。请求已由这里结束、
        # 失败又只有这一种，就是断开本身，
        # 当作应用返回、照样补结束块。按类型认而不按来源认：结束以后应用里别处抛的同一种也算断开。上游修好就删掉。
        if not (ended.is_set() and _only_broken(error)):
            raise


def _only_broken(error: BaseException) -> bool:
    if isinstance(error, BaseExceptionGroup):
        return all(_only_broken(leaf) for leaf in error.exceptions)
    return isinstance(error, anyio.BrokenResourceError)


# Anycorn 对 HTTP/1.1 明文连接宣告这两个扩展，由它用 os.sendfile 替应用发文件。asyncio 上客户端读得慢、发送缓冲区
# 写满时，它要往 selector 里再登记这个 socket 等可写，而 anyio 的 transport 已经占着它，asyncio 拒绝，连接关在半截
# （Hypermorph#062；已报上游 https://github.com/davidbrochart/anycorn/issues/95，anycorn 0.20.1 仍未修。那边的修法是
# asyncio 上改用 loop.sendfile，等 AnyIO 给 socket 流加上 sendfile：https://github.com/agronholm/anyio/pull/1283）。
# 不宣告，Starlette 的 FileResponse 就自己读文件、经 http.response.body 发。两种后端走同一条路：本机交出的页面用不上
# 零拷贝。_Responses 也因此认得出每个响应的结束：它只认 http.response.body。anycorn 接上 loop.sendfile 并发版、升级以后
# 删掉。
_FILE_SENDS = frozenset({"http.response.pathsend", "http.response.zerocopysend"})


def _without_file_send(app: ASGIApp) -> ASGIApp:
    """交给应用的 HTTP scope 不带服务器替应用发文件的扩展；原 scope 不动。"""

    async def call(scope: Scope, receive: Receive, send: Send) -> None:
        extensions = scope.get("extensions") or {}
        if scope["type"] == "http" and not _FILE_SENDS.isdisjoint(extensions):
            scope = {**scope, "extensions": {name: value for name, value in extensions.items() if name not in _FILE_SENDS}}
        await app(scope, receive, send)

    return call


class RuntimeServer[T = None]:
    """应用生命周期、Runtime 收束和网络排空的单次运行宿主。

    ``runtime_owner`` 说出 Runtime 的生命期归不归这台服务器。值为 ``server`` 时，
    服务器在网络任务内进入 Runtime，停止时收束并退出它；值为 ``external`` 时，
    Runtime 是借来的，外部宿主已经进入它、也由外部宿主结束它，它比网络活得久
    （工作台局部停止服务以后 Runtime 仍可用），服务器只负责网络与应用生命周期。
    进入与收束总是同一个拥有者，所以只有这两种：服务器进入却不收束的组合不存在；
    让 ASGI 的 lifespan 进入 Runtime，退出就排在网络排空之后，给不了宿主持有的
    应用要的顺序。
    声明 ``server`` 却交来一个已经被别人进入的 Runtime，是装配方说的所有权与实际不符：
    :meth:`serve` 当场以 ``RuntimeContextError`` 失败，不开始服务，不静默地借用它。

    这个选择由装配方给出：宿主可以请求同一份工作收束，但任务组仍须由进入者
    退出。两种装配的网络关闭关系见 :ref:`实际应用与网络宿主的生命周期`；Runtime 的
    请求与上下文退出关系见 :ref:`资源跟随上下文::Runtime 的资源作用域`。

    ``application`` 是宿主持有的应用：Runtime 进入以后、网络开始之前进入，停止时在收尾之后、
    收束 Runtime 之前退出；进入时的失败由 :meth:`serve` 交付，应用交出的值由 :attr:`application`
    读取（见 :ref:`宿主持有应用`）。宿主把 ``request_stop`` 交给它：应用调用它就是第一次停止请求，
    ``serve()`` 正常返回。

    ``wind_down`` 是应用的收尾协程函数。运行阶段的第一次停止请求先等它结束，
    此时 Runtime 仍在接纳工作、观察仍然连着；它结束、失败或被第二次停止请求
    取消以后，宿主再收束 Runtime 与网络。它抛出的错误不阻止收束，随其他清理
    错误一起由 :meth:`serve` 交付。宿主里还有别的长连接（如 MCP 的 GET 长流）时，
    也在这里让它们结束，见 :ref:`实际应用与网络宿主的生命周期`。

    应用在服务期间自己退场时，宿主当场以 ERROR 写下原因，随后像收到第一次停止请求一样收束：
    ``wind_down`` 照常运行，另一个还活着的应用照常退出，只有退场者自己的退出不再等；
    :meth:`serve` 交付这份原因（见 :ref:`实际应用与网络宿主的生命周期`）。
    """

    def __init__(
        self,
        app: ASGIApp,
        runtime: Runtime,
        *,
        host: str = "127.0.0.1",
        port: int = 8000,
        runtime_owner: Literal["server", "external"] = "server",
        wind_down: Callable[[], Awaitable[object]] | None = None,
        application: Application[T] | None = None,
    ) -> None:
        if runtime_owner not in {"server", "external"}:
            raise ValueError("runtime_owner must be 'server' or 'external'")
        self.app = app
        self._runtime = runtime
        self._runtime_owner = runtime_owner
        self._wind_down = wind_down
        self._responses = _Responses(app)
        self.host = host
        self.port = port
        self.config = ListenerConfig()
        self.config.bind = [f"{host}:{port}"]
        self.config.accesslog = None
        self._stop = anyio.Event()
        # 第二次停止请求：不再等收尾与持有的应用退出。应用退场不设它——退场者自己的退出已经结束，
        # 收尾与还活着的应用的退出照常进行（收尾可能正是让网络排空的那一步）。
        self._hurry = anyio.Event()
        self._finished = anyio.Event()
        self._lifespan = ApplicationLifespan(self._responses, on_ended=self._lifespan_ended)
        self._hosted = None if application is None else HostedApplication(application, on_ended=self._hosted_ended, on_stop_requested=self._begin_stop)
        self._hosted_closed = False
        # 持有的应用没有失败地退场时没有别人交付原因，宿主自己交付。
        self._ended_cause: ApplicationEndedError | None = None
        # lifespan 里的应用退场的原因只经 on_ended 交来，不经 Manager 抛出（见 ApplicationLifespan 的说明），宿主自己交付。
        self._lifespan_cause: BaseException | None = None
        # 网络宿主的 lifespan 已经启动：此前的停止是启动阶段的停止，取消还在进行的启动。
        self._network_started = False
        self._listening = anyio.Event()
        self._serving = False

    @property
    def address(self) -> str:
        """返回服务装配时的公共连接地址。"""

        return f"http://{self.host}:{self.port}"

    @property
    def application(self) -> T:
        """宿主持有的应用交出的值；应用进入以后、退出以前可读。

        :raises RuntimeError: 没有交给宿主应用，或应用尚未进入、已经退出。
        """

        hosted = self._hosted
        if hosted is None or not hosted.entered or hosted.done.is_set():
            raise RuntimeError("RuntimeServer holds no running application")
        return cast(T, hosted.value)

    def request_shutdown(self) -> None:
        """请求停止，实际结果由正在运行的 ``serve()`` 交付。

        第一次请求开始停止；再次请求取消还在进行的应用收尾与持有的应用的退出。
        应用在服务期间退场时停止已经开始，此后的第一次请求就算作再次请求。
        """

        if self._stop.is_set():
            self._hurry.set()
        self._begin_stop()

    def _begin_stop(self) -> None:
        # 应用退场也从这里开始停止：它不是一次“再次请求”，不取消收尾与还活着的应用的退出。
        self._stop.set()
        if self._serving and not self._network_started:
            self._lifespan.cancel_startup()
            if self._hosted is not None and not self._hosted.entered:
                self._hosted.cancel()

    def _application_ended(self, cause: BaseException) -> None:
        logger.error("the application ended while serving; the host is stopping", exc_info=cause)
        self._begin_stop()

    def _lifespan_ended(self, cause: BaseException) -> None:
        self._lifespan_cause = cause
        self._application_ended(cause)

    def _hosted_ended(self, error: BaseException | None) -> None:
        if error is None:
            error = self._ended_cause = ApplicationEndedError("the application returned before the host asked it to stop, without calling request_stop")
        self._application_ended(error)

    async def _close_runtime(self) -> None:
        if self._runtime_owner != "external":
            await self._runtime.shutdown()

    async def shutdown(self) -> None:
        """等待宿主收束；尚未启动时在当前任务内结束 Runtime。"""

        self.request_shutdown()
        if self._serving:
            await self._finished.wait()
        else:
            await self._close_runtime()

    @staticmethod
    async def _serve_network(app: ASGIApp, config: Config, trigger: Callable[[], Awaitable[None]], task_status: anyio.abc.TaskStatus[list[str]]) -> None:
        """把应用、配置与关闭触发器交给 Anycorn；它经 ``task_status`` 报告监听好了的那一刻，就是宿主的就绪。"""

        await anycorn.serve(cast(ASGIFramework, app), config, shutdown_trigger=trigger, task_status=task_status)

    async def serve(
        self,
        sockets: list[socket.socket] | None = None,
        *,
        signals: bool = False,
        task_status: anyio.abc.TaskStatus[None] = anyio.TASK_STATUS_IGNORED,
    ) -> None:
        """先结束 Runtime 和观察，再排空网络、退出应用。

        宿主任务组持有运行与信号接收。应用 Manager 的所有者屏蔽外部取消；
        启动取消直接请求实际 lifespan 作用域，运行中取消转换为停止事件。
        这些请求完成后，调用方的取消和实际清理错误一起交付。

        要等它可以服务时，用 ``await tasks.start(server.serve, sockets)``：持有的应用已经进入、两份 lifespan 都已启动、
        监听 socket 已经 listen 时 ``start`` 返回，此后连上来的请求会得到回答（见 :ref:`实际应用与网络宿主的生命周期`）。
        就绪之前 serve 失败（应用进入失败、绑定失败），失败从 ``start`` 抛出；就绪之前被停止（应用还在进入时请求停止），
        serve 没有失败地结束、从没就绪，``start`` 抛出 AnyIO 的 ``RuntimeError``（任务没有报告就绪就结束了）。
        """

        if self._serving or self._finished.is_set():
            raise RuntimeError("RuntimeServer can only serve once")
        self._serving = True
        errors: list[BaseException] = []
        cancelled: BaseException | None = None
        run_done = anyio.Event()

        try:
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(self._run_application, sockets, errors, run_done, name="hypermorph-http-owner")
                if signals:
                    tasks.start_soon(self._receive_signal, errors, name="hypermorph-signal")
                try:
                    await _first_of(self._listening, run_done)
                    # 监听与结束可能在同一拍里都到了：已经结束的不报告就绪，结局交给 start 的等待者。
                    if not run_done.is_set():
                        task_status.started()
                    await run_done.wait()
                except anyio.get_cancelled_exc_class() as error:
                    cancelled = error
                    self.request_shutdown()
                    with anyio.CancelScope(shield=True):
                        await run_done.wait()
                finally:
                    tasks.cancel_scope.cancel()
                    tasks.cancel_scope.shield = True
        finally:
            self.config.close_sockets()
            for listener in sockets or ():
                listener.close()
            self._serving = False
            self._finished.set()
        if errors:
            if cancelled is not None:
                errors.insert(0, cancelled)
            raise BaseExceptionGroup("HTTP host failures", errors)
        if cancelled is not None:
            raise cancelled

    async def _receive_signal(self, errors: list[BaseException]) -> None:
        try:
            with anyio.open_signal_receiver(signal.SIGINT, signal.SIGTERM) as incoming:
                # 第一次开始停止，第二次取消应用收尾；接收器随后退出，再来的信号
                # 按进程默认的方式处理。
                await anext(incoming)
                self.request_shutdown()
                await anext(incoming)
        except anyio.get_cancelled_exc_class():
            raise
        except BaseException as error:
            errors.append(error)
        self.request_shutdown()

    async def _run_application(
        self,
        sockets: list[socket.socket] | None,
        errors: list[BaseException],
        done: anyio.Event,
    ) -> None:
        """持有实际应用到网络结束，启动取消和清理结果再交回 serve 等待者。"""

        with anyio.CancelScope(shield=True):
            try:
                async with AsyncExitStack() as owned:
                    if self._runtime_owner == "server":
                        await owned.enter_async_context(self._runtime)
                    manager = await owned.enter_async_context(LifespanManager(self._lifespan, startup_timeout=None, shutdown_timeout=None))
                    self.config.listeners = sockets
                    await self._listen(manager.app, errors)
            except BaseException as error:
                self._record_failure(errors, error)
            finally:
                if self._lifespan_cause is not None:
                    errors.insert(0, self._lifespan_cause)
                try:
                    await self._close_runtime()
                except BaseException as error:
                    self._record_failure(errors, error)
                done.set()

    @staticmethod
    def _record_failure(errors: list[BaseException], error: BaseException) -> None:
        # 内部标记唤醒 Manager：启动停止没有原因要交；服务期间退场的原因已经由宿主自己记下。
        # 调用者真实取消由 serve 单独交付。
        markers = (_StartupCancelled, _EndedWhileServing)
        if isinstance(error, BaseExceptionGroup):
            _, failure = error.split(markers)
        else:
            failure = None if isinstance(error, markers) else error
        if failure is not None and not any(failure is previous for previous in errors):
            errors.append(failure)

    async def _listen(self, app: ASGIApp, errors: list[BaseException]) -> None:
        @asynccontextmanager
        async def ready(_: Starlette) -> AsyncIterator[None]:
            self._network_started = True
            yield

        async def trigger() -> None:
            await self._stop.wait()
            await self._run_wind_down(errors)
            await self._close_hosted(errors)
            try:
                await self._close_runtime()
            except anyio.get_cancelled_exc_class():
                raise
            except BaseException as error:
                errors.append(error)
            # 不按所有权分：Runtime 到这里仍在接纳工作，它承载的观察就不会自己结束（外部持有的
            # Runtime 局部停止），由传输结束，否则网络排空等它们。Runtime 已经开始关闭时（自己收束了，
            # 或外部拥有者先关了它），观察正带着最终 Snapshot 与 closed/ended 收尾，这时去结束会把
            # 那几帧切掉。
            if self._runtime.accepting:
                self._responses.end()

        # 包装层通知就绪，请求进入已经由 Manager 持有的实际应用。
        network = Starlette(routes=[Mount("/", app=app)], lifespan=ready)
        async with anyio.create_task_group() as tasks:
            try:
                if await self._enter_hosted(tasks):
                    await self._serve_network(_without_file_send(network), self.config, trigger, _Ready(self._listening))
            finally:
                await self._close_hosted(errors)
                await self._close_runtime()

    async def _enter_hosted(self, tasks: anyio.abc.TaskGroup) -> bool:
        """进入持有的应用；返回是否开始服务。启动阶段的停止取消进入，不服务也没有原因要交。"""

        hosted = self._hosted
        if hosted is None:
            return True
        tasks.start_soon(hosted.run, self._runtime, name="hypermorph-http-application")
        await hosted.started.wait()
        if hosted.failure is not None:
            hosted.failure.deliver()
        # 进入期间请求了停止的应用（它自己说要走，或外部停止赶在网络开始之前）是启动阶段的停止：不开始服务。
        # yield 之前同步请求、中间没有检查点的应用照样交出了值，单看 entered 会先报就绪、开网络再立刻停；
        # 交出的值由 _listen 的 finally 照常退出。
        return hosted.entered and not self._stop.is_set()

    async def _close_hosted(self, errors: list[BaseException]) -> None:
        hosted = self._hosted
        if hosted is None or not hosted.entered or self._hosted_closed:
            return
        self._hosted_closed = True
        async with anyio.create_task_group() as tasks:

            async def cancel_on_second_request() -> None:
                await self._hurry.wait()
                hosted.cancel()

            tasks.start_soon(cancel_on_second_request)
            try:
                await hosted.close()
            except (Exception, BaseExceptionGroup) as error:
                errors.append(error)
            tasks.cancel_scope.cancel()
        if self._ended_cause is not None:
            errors.append(self._ended_cause)

    async def _run_wind_down(self, errors: list[BaseException]) -> None:
        if self._wind_down is None or self._hurry.is_set():
            return
        wind_down = self._wind_down
        async with anyio.create_task_group() as tasks:

            async def skip_on_second_request() -> None:
                await self._hurry.wait()
                tasks.cancel_scope.cancel()

            tasks.start_soon(skip_on_second_request)
            try:
                await wind_down()
            except Exception as error:
                errors.append(error)
            tasks.cancel_scope.cancel()

    def run(self, sockets: list[socket.socket] | None = None) -> None:
        """进程入口用 Trio 运行同一 AnyIO 应用。

        :param sockets: 已经绑定的监听 socket，原样交给 :meth:`serve`；不给时按 ``host``/``port`` 绑定。
            监督者（测试夹具、systemd 的 socket activation）先绑定端口、经文件描述符交给进程时用它：
            号码从绑定起一直有主，进程重启也接着用同一个，没有“先探空闲端口、再交给进程”的空档。
        """

        anyio.run(self.serve_signals, sockets, backend="trio")

    async def serve_signals(self, sockets: list[socket.socket] | None = None) -> None:
        """接收进程信号并运行宿主；``sockets`` 同 :meth:`run`。"""

        await self.serve(sockets, signals=True)


class _Ready:
    """Anycorn 的 ``task_status``：它报告监听好了，宿主的就绪事件随之设置（交回的地址宿主自己知道，不用）。"""

    def __init__(self, listening: anyio.Event) -> None:
        self._listening = listening

    def started(self, value: list[str] | None = None) -> None:
        self._listening.set()


async def _first_of(*events: anyio.Event) -> None:
    """等到其中一个事件被设置。"""

    async with anyio.create_task_group() as race:

        async def until(event: anyio.Event) -> None:
            await event.wait()
            race.cancel_scope.cancel()

        for event in events:
            race.start_soon(until, event)
