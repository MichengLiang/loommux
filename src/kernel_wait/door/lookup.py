"""按名字取一个 kernel 的句柄：HTTP 的路由与 MCP 的工具问的是同一处。"""

from __future__ import annotations

from typing import Any

from hypermorph import ObjectHandle, ObjectNotFoundError, PythonClient


class NoKernelError(LookupError):
    """这个名字下没有 kernel：没有这个对象，或它是守护者、看板、在场簿。路由回 404，MCP 门交回同一句。"""

    def __init__(self, name: str) -> None:
        super().__init__(f"没有叫 {name} 的 kernel")


async def find_kernel(client: PythonClient, name: str) -> ObjectHandle[Any]:
    """取这个名字的 kernel 的句柄。

    :raises NoKernelError: 没有这个对象，或它不是 kernel（守护者、看板与在场簿也住在同一个目录里，它们没有格子可交）。
    """

    try:
        handle = await client.get(name)
    except ObjectNotFoundError:
        raise NoKernelError(name) from None
    if handle.descriptor.qualname != "Kernel":
        raise NoKernelError(name)
    return handle
