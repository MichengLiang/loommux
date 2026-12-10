"""应用 lifespan 的取消属于应用任务；握手和后台运行由 LifespanManager 完成。"""

from __future__ import annotations

from collections.abc import Callable

import anyio
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class LifespanFailureError(RuntimeError):
    """应用以 ASGI failed 消息结束，或在服务期间没有原因地结束时，交付的阶段与说明。

    ``phase`` 是 ``startup``、``shutdown`` 或 ``serving``：最后一种表示应用报告过启动完成，
    在宿主请求停止之前就正常返回了。
    """

    def __init__(self, phase: str, message: str) -> None:
        self.phase, self.message = phase, message
        super().__init__(f"ASGI lifespan {phase} failed: {message}")


class _StartupCancelled(BaseException):
    """启动尚未完成时停止应用，使 Manager 的启动等待获得结束结果。"""


class _EndedWhileServing(BaseException):
    """应用在服务期间退场、宿主收束完以后结束 Manager 的等待；原因已经交给 ``on_ended``，由宿主单独交付。"""


class ApplicationLifespan:
    """给实际 ASGI 应用的 lifespan 一个独立取消作用域。

    启动阶段 Manager 正在等待应用报告启动完成，实际应用则可能等待外部资源。
    停止请求取消实际应用的作用域，让应用的调用栈展开并执行清理；Manager 的
    所有者仍等待后台应用退出。如果连同 Manager 所有者一起中断，就失去了
    等待应用清理和取得结束原因的交接位置。宿主因此屏蔽 Manager 所有者，
    通过 ``cancel_startup()`` 向应用作用域提出请求。

    取消请求可能早于应用任务进入作用域，先保存请求再在进入时投递取消。
    作用域由实际应用任务进入并退出，清理结束后才抛出内部启动停止标记，
    唤醒 Manager 的等待；调用方自己的取消仍由服务器的等待路径交付。

    应用也可以发送 ASGI failed 消息而不抛出 Python 异常。适配保存消息的
    阶段与说明，在应用返回后交付
    :class:`hypermorph.http.lifespan.LifespanFailureError`，因为消息到达本身不表示
    应用的 ``finally`` 已经完成。若应用随后抛出原始异常，
    它直接向上传播，失败消息不会替换这份原因。

    应用常在 lifespan 里持有自己的任务组。后台任务失败时，任务组取消它的宿主，也就是应用的
    lifespan 任务；应用就在没有人请求停止时退场了。网络宿主若只等停止请求，就会一直把请求交给
    已经退场的应用。

    适配因此记下宿主是否已经送出 ``lifespan.shutdown``：应用报告启动完成以后、停止送达以前
    结束，无论抛出异常还是正常返回，都在应用的清理结束以后交给 ``on_ended``。正常返回没有
    原因，交出阶段为 ``serving`` 的 :class:`LifespanFailureError`。``on_ended`` 是这份原因唯一的
    交付通道：适配随后只等宿主送出停止，再以内部标记结束 Manager 的等待，原因本身不经过
    Manager。原因若沿原路抛出，两种后端上的结局不同：asyncio 上 LifespanManager 的后台是一个
    任务，结果留到 Manager 退出时才交出；trio 上后台是一个 nursery，原因一抛出就取消 Manager
    所在的主体——网络与 Runtime 的收束被打断，观察者读不到 ``closed``，交付的组里还多了这次
    取消。

    lifespan 任务以取消结束不算退场：那是持有它的一方（Manager 的后台、宿主）在结束它，例如
    网络主体失败时 Manager 取消后台。取消原样抛出，不交给 ``on_ended``。
    """

    def __init__(self, app: ASGIApp, *, on_ended: Callable[[BaseException], None]) -> None:
        self.app = app
        self.started = False
        self._on_ended = on_ended
        self._scope: anyio.CancelScope | None = None
        self._cancel_requested = False

    def cancel_startup(self) -> None:
        """请求停止尚未完成的应用启动，作用域仍由应用任务自己退出。"""

        if self.started:
            return
        self._cancel_requested = True
        if self._scope is not None:
            self._scope.cancel()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "lifespan":
            await self.app(scope, receive, send)
            return
        exchange = _Exchange(self, receive, send)
        with anyio.CancelScope() as cancellation:
            self._scope = cancellation
            if self._cancel_requested:
                cancellation.cancel()
            await self._run(scope, exchange)
        if cancellation.cancel_called:
            raise _StartupCancelled
        if exchange.failure is not None:
            raise exchange.failure

    async def _run(self, scope: Scope, exchange: _Exchange) -> None:
        """运行应用；它在服务期间退场时把原因交给 ``on_ended``，等宿主送出停止再结束。"""

        try:
            await self.app(scope, exchange.receive, exchange.send)
        except BaseException as error:
            if _is_cancellation(error) or not self.started or exchange.stopping:
                raise
            self._on_ended(error)
        else:
            if not self.started or exchange.stopping:
                return
            self._on_ended(LifespanFailureError("serving", "the application lifespan returned before the host asked it to stop"))
        # 等宿主自己收束完：trio 上 Manager 的后台是 nursery，这里一抛出就取消网络与 Runtime 的收束。
        while not exchange.stopping:
            await exchange.receive()
        raise _EndedWhileServing


def _is_cancellation(error: BaseException) -> bool:
    """取消异常，或去掉取消以后什么都不剩的组。"""

    cancelled = anyio.get_cancelled_exc_class()
    if isinstance(error, BaseExceptionGroup):
        return error.split(cancelled)[1] is None
    return isinstance(error, cancelled)


class _Exchange:
    """一次 lifespan 握手经过适配的两个方向：应用报告了什么，宿主是否已经送出停止。"""

    def __init__(self, owner: ApplicationLifespan, receive: Receive, send: Send) -> None:
        self._owner = owner
        self._receive = receive
        self._send = send
        self.failure: LifespanFailureError | None = None
        self.stopping = False

    async def send(self, message: Message) -> None:
        if message["type"] == "lifespan.startup.complete":
            self._owner.started = True
        if message["type"] in {"lifespan.startup.failed", "lifespan.shutdown.failed"}:
            # 握手仍接收原消息；失败结果等实际应用栈退出后交付。
            phase = message["type"].split(".")[1]
            self.failure = LifespanFailureError(phase, message.get("message", ""))
        await self._send(message)

    async def receive(self) -> Message:
        message = await self._receive()
        if message["type"] == "lifespan.shutdown":
            self.stopping = True
        return message


__all__ = ["LifespanFailureError"]
