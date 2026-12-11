"""按号取一个 kernel 的句柄：HTTP 的路由与 MCP 的工具问的是同一处。"""

from __future__ import annotations

from typing import Any

from hypermorph import ObjectHandle, ObjectNotFoundError, PythonClient

from loommux.contract.names import kernel_id_problem


class NoKernelError(LookupError):
    """这个号下没有 kernel，或写的不是号。路由回 404，MCP 门交回同一句。"""


async def find_kernel(client: PythonClient, kernel: str) -> ObjectHandle[Any]:
    """取这个号的 kernel 的句柄。

    写的不是号（例如一句描述，或守护者、看板、在场簿的身份）就当场说出号怎样写，不去目录里找。

    :raises NoKernelError: 写的不是号，或没有这个号的 kernel。
    """

    if (problem := kernel_id_problem(kernel)) is not None:
        raise NoKernelError(problem)
    try:
        handle = await client.get(kernel)
    except ObjectNotFoundError:
        raise NoKernelError(f"没有号为 {kernel} 的 kernel") from None
    return handle
