"""Python 客户端持有传输与已进入的观察会话。"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Coroutine
from functools import partial
from typing import TYPE_CHECKING, Any, overload

import anyio

from hypermorph.failures import Failure
from hypermorph.objects.contracts import require_contract
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.state import ObservationFrame

from .handle import ObjectHandle
from .observation import ObservationSession
from .transport import ClientTransport

if TYPE_CHECKING:
    from os import PathLike

    import httpx

    from hypermorph.content import Content
    from hypermorph.runtime import Runtime


class ClientClosedError(RuntimeError):
    """关闭后的客户端或它生成的旧句柄再次提交操作时抛出。"""


def _same[T](value: T) -> T:
    return value


class PythonClient:
    """从本地或远程传输中取得 Python 形状的对象句柄。

    一次观察读取可以长时间等待下一帧；远端 Runtime 也可以比客户端运行更久。
    客户端关闭因此主动收束已登记观察，等待它们的读取和清理完成，再释放共同
    使用的传输，而不等待观察自然耗尽。本地传输使用应用提供的 Runtime，
    客户端结束自己的资源，应用仍拥有 Runtime。

    读取任务与共享清理任务属于客户端任务组。调用者等待这些任务的结果凭证；
    取消某个等待不移交资源所有权。会话关闭取消自己的读取，客户端关闭收束
    全部会话。每个任务的失败交给对应结果凭证，最后与清理原因一起交付。

    内部任务组覆盖客户端上下文正文，由进入客户端的任务在退出时结束；
    ``aclose()`` 可以从其他任务请求共享收束。调用方式见
    :ref:`观察完整状态与原始帧`。

    客户端也是“谁在用”的那一方：``caller`` 是这条连接的署名，一个关联用的标签，人、程序、组件或一次运行都行。
    每条命令带着它，声明了 :class:`~hypermorph.objects.fields.Caller` 参数的命令据此记下是谁按的。
    """

    def __init__(self, transport: ClientTransport, *, caller: str | None = None) -> None:
        """绑定一个遵守 ClientTransport 的传输实现。

        :param transport: 本地或网络对象传输。
        :param caller: 这条连接的署名；不写时请求不带署名，要知道调用者的命令被拒绝，
            除非它的调用者参数有默认值。
        """

        self._transport = transport
        self._caller = caller
        self._observations: set[ObservationSession[Any, Any]] = set()
        self._closed = False
        self._closing = False
        self._close_done = anyio.Event()
        self._close_failure: Failure | None = None
        self._tasks: anyio.abc.TaskGroup | None = None
        self._owner_id: int | None = None

    def _ensure_open(self) -> None:
        """句柄和客户端入口共同检查客户端生命周期。

        工作台的客户端（``workbench/client.py``）覆写它：那里还要看桥接与宿主的客户端关了没有。它也直接写 ``_closed``。
        """

        if self._closed:
            raise ClientClosedError("PythonClient is closed")
        if self._tasks is None:
            raise RuntimeError("enter PythonClient before using it")

    def _begin_observation[R](self, session: ObservationSession[Any, R], start: Callable[[], AsyncGenerator[R]]) -> AsyncGenerator[R]:
        self._ensure_open()
        self._observations.add(session)
        return start()

    def _make_observation[T](
        self,
        object_id: str,
        convert: Callable[[ObservationFrame], T],
    ) -> ObservationSession[T]:
        """建立默认观察会话；工作台的客户端覆写它，把会话接到宿主线程（``workbench/client.py``）。"""

        return ObservationSession(self, partial(self._transport.watch, object_id), convert)

    def _end_observation(self, session: ObservationSession[Any, Any]) -> None:
        self._observations.discard(session)

    @classmethod
    def local(cls, runtime: Runtime, *, caller: str | None = None) -> PythonClient:
        """创建直接走真实 Runtime 路径的进程内客户端。

        运行时在这个入口才导入：只连远端的使用者不为它付钱（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。

        :param runtime: 已打开对象的 Runtime。
        :param caller: 这条连接背后是谁（见类说明）。
        :returns: 使用 LocalTransport 的 PythonClient。
        """

        from .local import LocalTransport

        return cls(LocalTransport(runtime), caller=caller)

    @classmethod
    def remote(cls, base_url: str, *, client: httpx.AsyncClient | None = None, caller: str | None = None) -> PythonClient:
        """连接远端对象；自建连接池由客户端结束，注入连接仍归注入者。

        网络依赖在这个入口才导入，本地对象旅程继续只依赖核心包。

        :param caller: 这条连接背后是谁（见类说明）。
        """

        from hypermorph.http.client import HttpTransport

        return cls(HttpTransport(base_url, client=client), caller=caller)

    @overload
    async def get(self, object_id: str, *, as_type: None = None) -> ObjectHandle: ...

    @overload
    async def get[H: ObjectHandle[Any]](self, object_id: str, *, as_type: type[H]) -> H: ...

    async def get(self, object_id: str, *, as_type: type[ObjectHandle[Any]] | None = None) -> ObjectHandle[Any]:
        """取得动态或应用发布的具体句柄，先核对调用方依赖的契约。

        :param object_id: 目标对象身份。
        :param as_type: 从领域定义生成的具体句柄类型。
        :returns: 保留实际描述的对象句柄。
        :raises TypeError: ``as_type`` 没有以 ``domain=`` 声明领域类。
        :raises ContractMismatchError: 对象的公开定义与 ``as_type`` 声明的契约不同。
        """

        self._ensure_open()
        descriptor = await self._transport.describe(object_id)
        if as_type is None:
            return ObjectHandle(self, descriptor)
        require_contract(as_type.__contract__(), descriptor)
        return as_type(self, descriptor)

    async def objects(self) -> tuple[ObjectDescriptor, ...]:
        """读取可访问对象的公开描述列表。

        :returns: 可访问对象描述元组。
        """

        self._ensure_open()
        return await self._transport.objects()

    def directory(self) -> ObservationSession[tuple[ObjectDescriptor, ...], tuple[ObjectDescriptor, ...]]:
        """观察目录：此刻开着哪些对象，之后每次有对象打开或结束（:ref:`目录在同一份观察里`）。

        与句柄的 ``observe()`` 同一种会话：进入时取得第一份目录，离开时释放；客户端关闭时结束还没
        退出的会话。每一项是此刻开着的对象的描述，按身份排序，各带它的一生：同一个身份关了又开，
        两份目录里身份相同、一生不同。目录是最终一致的值，读得慢时直接拿到最新的一份。Runtime
        结束时，取完最后一份以后迭代正常结束。

        本地客户端接到 :meth:`~hypermorph.runtime.Runtime.directory`，远程客户端接到
        ``GET /objects/directory``，两边得出同一结论。

        :returns: 尚未进入的观察会话。
        """

        return ObservationSession(self, self._transport.directory, _same)

    async def upload(self, source: bytes | str | PathLike[str], media_type: str) -> Content:
        """把一份字节送进服务的内容仓，交回它的引用，再把引用交给命令（字节先上传、引用再交给命令，:ref:`二进制的值：大的挪到行外`）。

        同样的字节摘要相同：传过的再传一次，交回同一个引用，结果未知时可以放心重传。只有远程客户端有字节的路；
        本地的应用直接用自己打开的 :class:`~hypermorph.content.ContentStore`。

        :param source: 字节本身，或一个文件的路径。
        :param media_type: 它是什么，``type/subtype``，例如 ``audio/wav``。
        :raises ~hypermorph.content.MediaTypeError: 类型不是 ``type/subtype``。
        :raises TypeError: 本地客户端。
        """

        self._ensure_open()
        return await self._transport.upload(source, media_type)

    async def download(self, content: Content) -> bytes:
        """从服务的内容仓取回一份字节。

        :raises ~hypermorph.content.ContentNotFoundError: 内容仓里没有它。
        :raises TypeError: 本地客户端（见 :meth:`upload`）。
        """

        self._ensure_open()
        return await self._transport.download(content)

    def _start_owned(self, function: Callable[[], Coroutine[Any, Any, None]], *, name: str) -> anyio.TaskHandle[None]:
        """客户端任务组持有读取与清理；各任务把失败交给对应结果凭证。"""

        assert self._tasks is not None
        return self._tasks.start_soon(function, name=name)

    async def aclose(self) -> None:
        """请求共享收束；取消等待者只结束该等待，资源由客户端任务组持有。"""

        if not self._closing:
            self._closing = True
            self._closed = True
            self._start_owned(self._finish_close, name="hypermorph-client-close")
        await self._close_done.wait()
        if self._close_failure is not None:
            self._close_failure.deliver()

    async def _finish_close(self) -> None:
        """主动收束客户端持有的观察，再释放传输资源。"""

        errors: list[BaseException] = []

        async def close_session(session: ObservationSession) -> None:
            try:
                await session.aclose()
            except BaseException as error:
                errors.append(error)

        # 收束由持有者屏蔽取消，独立会话全部结束后再关闭它们共同使用的传输。
        with anyio.CancelScope(shield=True):
            async with anyio.create_task_group() as group:
                for session in tuple(self._observations):
                    group.start_soon(close_session, session)
            try:
                await self._transport.aclose()
            except BaseException as error:
                errors.append(error)
            if errors:
                self._close_failure = Failure.of(BaseExceptionGroup("client cleanup failures", errors))
            self._close_done.set()

    async def __aenter__(self) -> PythonClient:
        """进入客户端任务组；观察读取与收束均属于这份上下文。

        任务组跨越客户端的进入、使用和退出，由成对的上下文方法管理；
        所属资源见 :ref:`客户端持有观察与传输`。
        """

        if self._tasks is not None or self._closed:
            raise RuntimeError("PythonClient can only be entered once")
        self._owner_id = anyio.get_current_task().id
        self._tasks = anyio.create_task_group()
        await self._tasks.__aenter__()
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """所有者退出任务组；正文与资源清理的失败共同交付。"""

        assert self._tasks is not None
        if anyio.get_current_task().id != self._owner_id:
            raise RuntimeError("PythonClient context must exit in its owning task")
        errors: list[BaseException] = []
        # 使用既有任务组的屏蔽属性，使收束仍按进入时的取消作用域栈退出。
        self._tasks.cancel_scope.shield = True
        try:
            await self.aclose()
        except BaseException as error:
            errors.append(error)
        try:
            await self._tasks.__aexit__(None, None, None)
        except BaseException as error:
            errors.append(error)
        if isinstance(exc, BaseException):
            errors = [error for error in errors if error is not exc]
            if errors:
                raise BaseExceptionGroup("client body and cleanup failures", [exc, *errors])
        elif len(errors) == 1:
            raise errors[0]
        elif errors:
            raise BaseExceptionGroup("client cleanup failures", errors)
