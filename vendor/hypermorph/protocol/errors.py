"""HTTP 与客户端共享错误信封，异常类别和已知提交事实一起交付。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast

from hypermorph.clients.errors import RemoteCommandError, error_identifier, restore_error
from hypermorph.content import ContentNotFoundError, MediaTypeError
from hypermorph.objects.public_values import PublicValueError, Violation, wire_value
from hypermorph.runtime import (
    CommandArgumentsError,
    CommandNotFoundError,
    CommandUnavailableError,
    ObjectNotFoundError,
    RuntimeBoundaryError,
    RuntimeClosedError,
    RuntimeContextError,
    RuntimeReentrancyError,
)

from .models import ErrorMessage

BOUNDARY_ERRORS = (
    CommandArgumentsError,
    CommandNotFoundError,
    CommandUnavailableError,
    ObjectNotFoundError,
    RuntimeClosedError,
    RuntimeContextError,
    RuntimeReentrancyError,
)
# 协议自己的路由交出的错误，远端还原成同一种异常：除了 Runtime 的边界，还有内容仓的两种（见 :ref:`二进制的值：大的挪到行外` 的“字节的路”）。
PROTOCOL_ERRORS = (*BOUNDARY_ERRORS, ContentNotFoundError, MediaTypeError)


def error_payload(error: Exception, *, phase: str, committed: bool = False) -> dict[str, object]:
    """错误内容遵守公开值合同；异常不可编码时报告信封交付失败。"""

    return _envelope(
        error,
        lambda: {
            "identifier": error_identifier(type(error)),
            "message": str(error),
            "arguments": wire_value(list(error.args)),
            "data": wire_value(vars(error)),
            "phase": phase,
            "executed": phase in {"execution", "delivery"},
            "committed": committed,
        },
        committed,
    )


def remote_error_payload(error: RemoteCommandError) -> dict[str, object]:
    """把远端交来的错误拼回信封，是 :func:`error_from_payload` 的反向：事实全是服务端信封里的，原样放回。

    转交远端回答的一方（例如经远程客户端的 MCP 投影）用它，交出的信封与服务端发出的那一份相同。
    """

    return _envelope(
        error,
        lambda: {
            "identifier": error.identifier,
            "message": str(error),
            "arguments": wire_value(list(error.arguments)),
            "data": wire_value(error.data),
            "phase": error.phase,
            "executed": error.executed,
            "committed": error.committed,
        },
        bool(error.committed),
    )


def _envelope(error: Exception, fields: Callable[[], dict[str, Any]], committed: bool) -> dict[str, object]:
    try:
        message = ErrorMessage.model_validate(fields())
    except Exception as encoding:
        message = ErrorMessage(
            identifier=error_identifier(PublicValueError),
            message=f"cannot encode {type(error).__name__}: {encoding}",
            arguments=[str(encoding)],
            data={},
            phase="delivery",
            executed=True,
            committed=committed,
        )
    return {"detail": str(error), "error": message.model_dump()}


def error_from_payload(payload: dict[str, object], *, diagnostics: dict[str, object]) -> Exception:
    """恢复 SDK 固定边界异常；应用错误由具体句柄的共享契约恢复。"""

    message = ErrorMessage.model_validate(payload["error"])
    # 公开值失败没有接纳阶段；带着 admission 的同名信封不符合合同，按通用远端错误交付。
    if message.identifier == error_identifier(PublicValueError) and message.phase != "admission":
        # 违规随 data 过线；带回它们，远端调用方与本地调用方读到同一份结构。
        items = cast(list[Mapping[str, object]], message.data.get("violations", []))
        violations = [Violation(tuple(cast(list[str | int], item["path"])), cast(str | None, item["keyword"]), cast(dict[str, object], item["params"]), cast(str, item["message"])) for item in items]
        return PublicValueError(message.message, phase=message.phase, committed=message.committed, violations=violations)
    remote = RemoteCommandError(
        message.identifier,
        message.message,
        arguments=tuple(message.arguments),
        data=cast(dict[str, object], message.data),
        phase=message.phase,
        executed=message.executed,
        committed=message.committed,
        diagnostics=diagnostics,
    )
    return restore_error(remote, PROTOCOL_ERRORS)


def boundary_status(error: RuntimeBoundaryError) -> int:
    if isinstance(error, RuntimeClosedError):
        return 503
    if isinstance(error, CommandArgumentsError):
        return 400
    if isinstance(error, (ObjectNotFoundError, CommandNotFoundError)):
        return 404
    if isinstance(error, CommandUnavailableError):
        # 请求本身成立，与对象此刻的状态冲突；状态改变以后同一请求可以成功。
        return 409
    return 500
