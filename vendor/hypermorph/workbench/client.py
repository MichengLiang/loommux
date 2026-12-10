"""沿用 PythonClient 的契约投影，只替换工作台的资源与观察入口。"""

from __future__ import annotations

from collections.abc import Callable

import anyio

from hypermorph.clients import ClientClosedError, PythonClient
from hypermorph.clients.observation import ObservationSession
from hypermorph.objects.descriptors import ObjectDescriptor
from hypermorph.state import ObservationFrame

from .observation import WorkbenchObservationSession
from .transport import WorkbenchTransport


class WorkbenchClient(PythonClient):
    """已由 Workbench 进入的客户端；其原始资源位于宿主线程。"""

    def __init__(self, transport: WorkbenchTransport, *, caller: str | None = None) -> None:
        super().__init__(transport, caller=caller)
        self._workbench_transport = transport

    def _ensure_open(self) -> None:
        transport = self._workbench_transport
        if self._closed or transport.bridge.closed or transport.client._closed:
            raise ClientClosedError("Workbench client is closed")

    def _make_observation[T](
        self,
        object_id: str,
        convert: Callable[[ObservationFrame], T],
    ) -> ObservationSession[T]:
        self._ensure_open()
        transport = self._workbench_transport
        source = transport.bridge.call_sync(lambda: transport.client._make_observation(object_id, lambda frame: frame))
        return WorkbenchObservationSession(transport.bridge, source, convert)

    def directory(self) -> ObservationSession[tuple[ObjectDescriptor, ...], tuple[ObjectDescriptor, ...]]:
        self._ensure_open()
        transport = self._workbench_transport
        source = transport.bridge.call_sync(transport.client.directory)
        return WorkbenchObservationSession(transport.bridge, source, lambda directory: directory)

    async def aclose(self) -> None:
        self._closed = True
        if not self._workbench_transport.bridge.closed:
            await self._transport.aclose()

    async def __aenter__(self) -> WorkbenchClient:
        self._ensure_open()
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            # 外部单元格的取消仍需完成宿主客户端清理；上下文正文与
            # 清理失败一起交付，保持 PythonClient 的退出合同。
            with anyio.CancelScope(shield=True):
                await self.aclose()
        except BaseException as cleanup:
            if isinstance(exc, BaseException):
                raise BaseExceptionGroup("client body and cleanup failures", [exc, cleanup]) from None
            raise
