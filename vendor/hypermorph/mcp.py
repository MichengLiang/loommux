"""把一个对象投影成一组 MCP 工具：每条命令一个，加上拉一次的 ``snapshot`` 与会等的 ``wait``。

投影谁、三个动作在一问一答里各成什么形状，见 :ref:`MCP：给模型宿主的工具也从描述生成`。投影经一个 :class:`~hypermorph.clients.client.PythonClient`
读描述、按命令、观察，用的全是公开机制；它属于可选依赖 ``mcp``，``import hypermorph`` 不加载这里，也不加载
MCP 的包。

投影在两处接进宿主：:attr:`McpProjection.app` 是一个 ASGI 应用，挂在 HTTP 应用的某个路径下；
:meth:`McpProjection.serving` 由宿主持有的应用进入（:ref:`宿主持有应用`），进入期间这个 ASGI 应用才回答。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any, cast

from fastmcp import FastMCP
from fastmcp.tools import Tool, ToolResult
from mcp.shared.tool_name_validation import TOOL_NAME_REGEX
from mcp.types import TextContent, ToolAnnotations
from pydantic import PrivateAttr
from starlette.responses import PlainTextResponse
from starlette.types import Receive, Scope, Send

from hypermorph.clients.client import PythonClient
from hypermorph.clients.errors import RemoteCommandError, error_identifier
from hypermorph.clients.handle import ObjectHandle
from hypermorph.clients.help import command_help, object_help
from hypermorph.clients.waiting import wait
from hypermorph.http.arguments import arguments_schema
from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor
from hypermorph.objects.public_values import PublicValueError, wire_json, wire_value
from hypermorph.protocol.codec import snapshot_payload, snapshot_schema, value_schema
from hypermorph.protocol.errors import boundary_status, error_payload, remote_error_payload
from hypermorph.runtime import CommandArgumentsError, RuntimeBoundaryError
from hypermorph.state import Snapshot

__all__ = ["McpProjection", "ToolNameError"]

logger = logging.getLogger(__name__)


class ToolNameError(ValueError):
    """对象的命令投不成 MCP 工具：名字不合 MCP 的工具名规矩，或与投影自带的工具撞名。"""


class McpProjection:
    """一个对象投影成的 MCP 服务器。

    构造时只记下投影谁，不碰对象；:meth:`serving` 进入时经客户端读一次描述，登记工具。工具表在进入时定下，
    投影的是一个长期开着的控制面对象：它关了，工具交回“对象不在”。

    :param object_id: 投影的对象。
    :param until: ``wait`` 交回 ``reached`` 的条件，读 Snapshot 的状态，是状态的纯函数，例如“运行走到终态”；
        省略时 ``wait`` 只在对象结束、静默与到点时交回。
    :param on: ``wait`` 的静默看的那一部分，是状态的纯函数，例如“这一次运行的输出”；只有它变了才算动静。省略时看整个
        对象。与 ``until`` 一样由应用声明：模型只给秒数。
    :param name: MCP 服务器的名字，交给宿主显示；省略时取对象的类名。
    """

    def __init__(
        self,
        object_id: str,
        *,
        until: Callable[[Mapping[str, object]], bool] | None = None,
        on: Callable[[Mapping[str, object]], object] | None = None,
        name: str | None = None,
    ) -> None:
        self.object_id = object_id
        self._until = until
        self._on = on
        self._name = name
        self._serving: Any = None

    async def app(self, scope: Scope, receive: Receive, send: Send) -> None:
        """挂在 HTTP 应用某个路径下的 ASGI 应用，例如 ``app.mount("/mcp", projection.app)``，客户端连 ``…/mcp/``。

        :meth:`serving` 进入期间交给这一次的 MCP 服务；之外 HTTP 请求得到 503。挂载不转发 lifespan，
        直接把它当作根应用运行时，lifespan 在这里直接完成：会话管理由 :meth:`serving` 持有。
        """

        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        serving = self._serving
        if serving is None:
            if scope["type"] == "http":
                await PlainTextResponse("MCP projection is not serving", status_code=503)(scope, receive, send)
            return
        await serving(scope, receive, send)

    @asynccontextmanager
    async def serving(self, client: PythonClient) -> AsyncIterator[None]:
        """经 ``client`` 投影对象并开始回答 MCP 请求；退出时结束 MCP 的会话与它们的长流。

        署名就是 ``client`` 建立时写下的 ``caller``。``client`` 由调用方进入与关闭；对象要在进入之前已经打开。
        每次进入是一份新的 MCP 服务：同一个投影可以随应用再次进入。

        :raises ToolNameError: 命令名不合 MCP 的工具名规矩，或对象有一条叫 ``wait`` 的命令。
        :raises ObjectNotFoundError: 对象没有打开。
        """

        if self._serving is not None:
            raise RuntimeError(f"the MCP projection of {self.object_id!r} is already serving")
        handle = await client.get(self.object_id)
        descriptor = handle.descriptor
        server = FastMCP(self._name or descriptor.name, instructions=object_help(descriptor) or None)
        for tool in _tools(handle, self._until, self._on):
            server.add_tool(tool)
        http = server.http_app(path="/")
        async with http.lifespan(http):
            self._serving = http
            try:
                yield
            finally:
                self._serving = None


def _tools(handle: ObjectHandle, until: Callable[[Mapping[str, object]], bool] | None, on: Callable[[Mapping[str, object]], object] | None) -> list[Tool]:
    descriptor = handle.descriptor
    names = {command.name for command in descriptor.commands}
    for name in names:
        if TOOL_NAME_REGEX.fullmatch(name) is None:
            raise ToolNameError(f"{descriptor.object_id}.{name} cannot be an MCP tool name: MCP tool names are 1 to 128 of A-Z a-z 0-9 _ - .")
    if "wait" in names:
        raise ToolNameError(f"{descriptor.object_id} has a command named wait, which the projection's wait tool would shadow")
    return [
        *(_CommandTool.of(handle, command) for command in descriptor.commands),
        _SnapshotTool.of(handle),
        _WaitTool.of(handle, until, on),
    ]


def _with_definitions(schema: dict[str, Any], descriptor: ObjectDescriptor) -> dict[str, Any]:
    # 描述里的引用写成 #/$defs/X；每份工具的 schema 自成一份文档，共享定义放在它的根上。
    return {**schema, "$defs": dict(descriptor.schema_definitions)} if descriptor.schema_definitions else schema


def _copy(schema: Mapping[str, Any] | None) -> dict[str, Any]:
    return dict(schema or {})


def _answer(structured: dict[str, Any]) -> ToolResult:
    # 结构化内容给读得懂 outputSchema 的宿主；同一份 JSON 也作为文字，给只读文字的宿主。
    return ToolResult(content=[TextContent(type="text", text=wire_json(structured).decode())], structured_content=structured)


def _refusal(error: Exception, descriptor: ObjectDescriptor, where: str) -> ToolResult:
    """拒绝交回 ``isError``，内容是与 HTTP 错误信封同一份公开错误；没声明过的失败照 HTTP 500 的口径写日志。"""

    if isinstance(error, RemoteCommandError):
        # 远程客户端交来的是服务端的信封拆开以后的事实；原样拼回，服务端已经替缺陷写过日志。
        payload, defect = remote_error_payload(error), False
    elif isinstance(error, RuntimeBoundaryError):
        payload, defect = error_payload(error, phase="admission"), boundary_status(error) == 500
    elif isinstance(error, PublicValueError):
        payload, defect = error_payload(error, phase=error.phase, committed=error.committed), error.phase != "input"
    else:
        payload, defect = error_payload(error, phase="execution"), error_identifier(type(error)) not in descriptor.errors
    if defect:
        logger.error("%s failed with an undeclared %s: %s", where, type(error).__name__, error, exc_info=error)
    return ToolResult(content=[TextContent(type="text", text=wire_json(payload).decode())], structured_content=payload, is_error=True)


def _state_of(snapshot: Snapshot) -> dict[str, Any]:
    return cast(dict[str, Any], wire_value(snapshot_payload(snapshot)))


class _CommandTool(Tool):
    """一条命令：按参数名收值，交回 ``{"value": …}``；注解取命令的语义。"""

    _handle: ObjectHandle = PrivateAttr()
    _command: CommandDescriptor = PrivateAttr()

    @classmethod
    def of(cls, handle: ObjectHandle, command: CommandDescriptor) -> _CommandTool:
        descriptor = handle.descriptor
        tool = cls(
            name=command.name,
            description=command_help(command, descriptor.schema_definitions),
            parameters=_with_definitions(arguments_schema(command), descriptor),
            output_schema=_with_definitions(value_schema(command, _copy), descriptor),
            # MCP 不写 destructiveHint 时默认 true；没声明撤不回来的命令明写 false。别的提示描述里没有这项事实，不写。
            annotations=ToolAnnotations(readOnlyHint=command.read_only, destructiveHint=command.irreversible),
        )
        tool._handle, tool._command = handle, command
        return tool

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        handle, command = self._handle, self._command
        try:
            value = await handle.invoke_named(command.name, arguments)
            return _answer({"value": wire_value(value)})
        except ConnectionError:
            # 远程客户端够不着服务端：这不是对象的回答，没有公开错误可交，照常抛出，由 FastMCP 报成这次工具调用失败。
            raise
        except Exception as error:
            return _refusal(error, handle.descriptor, f"MCP tool {handle.descriptor.object_id}.{command.name}")


class _SnapshotTool(Tool):
    """拉：此刻的 Snapshot，与 ``GET /objects/{object_id}/snapshot`` 相同。"""

    _handle: ObjectHandle = PrivateAttr()

    @classmethod
    def of(cls, handle: ObjectHandle) -> _SnapshotTool:
        descriptor = handle.descriptor
        tool = cls(
            name="snapshot",
            description=f"{descriptor.object_id} 此刻的 Snapshot：版本、状态、此刻不能执行的命令与原因、冷不冷。",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            output_schema=_with_definitions(snapshot_schema(descriptor, _copy), descriptor),
            annotations=ToolAnnotations(readOnlyHint=True),
        )
        tool._handle = handle
        return tool

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            return _answer(_state_of(await self._handle.snapshot()))
        except ConnectionError:
            raise
        except Exception as error:
            return _refusal(error, self._handle.descriptor, f"MCP tool {self._handle.descriptor.object_id}.snapshot")


# MCP 自己的默认，不是长轮询的门的：一问一答的工具调用总要有个尽头，模型不写秒数也能等。
_WAIT_TIMEOUT_DEFAULT = 60

_WAIT_PARAMETERS = {
    "type": "object",
    "properties": {
        "timeout": {"type": "number", "exclusiveMinimum": 0, "default": _WAIT_TIMEOUT_DEFAULT, "description": "最多等多少秒"},
        "silence": {"type": "number", "exclusiveMinimum": 0, "description": "连续多少秒没有动静就先交回；省略时不因静默交回"},
    },
    "additionalProperties": False,
}


class _WaitTool(Tool):
    """推：SDK 的 :func:`~hypermorph.clients.wait`，``timeout`` 的默认值是 MCP 自己的，写在工具的参数 schema 里。"""

    _handle: ObjectHandle = PrivateAttr()
    _until: Callable[[Mapping[str, object]], bool] | None = PrivateAttr()
    _on: Callable[[Mapping[str, object]], object] | None = PrivateAttr()

    @classmethod
    def of(cls, handle: ObjectHandle, until: Callable[[Mapping[str, object]], bool] | None, on: Callable[[Mapping[str, object]], object] | None) -> _WaitTool:
        descriptor = handle.descriptor
        reasons = ["ended", "quiet", "timeout"] if until is None else ["reached", "ended", "quiet", "timeout"]
        condition = "" if until is None else "状态满足应用声明的条件时交回 reached；"
        quiet = "silence 秒没有新版本交回 quiet" if on is None else "silence 秒里应用声明看的那一部分没有变交回 quiet"
        tool = cls(
            name="wait",
            description=(f"等 {descriptor.object_id} 走到值得交回的时刻，交回 reason 与最后看到的 Snapshot。{condition}对象结束交回 ended，{quiet}，timeout 秒到了交回 timeout。等的期间对象照常接受命令。"),
            parameters=_WAIT_PARAMETERS,
            output_schema=_with_definitions(
                {
                    "type": "object",
                    "properties": {"reason": {"enum": reasons}, "snapshot": snapshot_schema(descriptor, _copy)},
                    "required": ["reason", "snapshot"],
                },
                descriptor,
            ),
            annotations=ToolAnnotations(readOnlyHint=True),
        )
        tool._handle, tool._until, tool._on = handle, until, on
        return tool

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            timeout, silence = _wait_arguments(arguments)
            wakeup = await wait(self._handle, self._until, timeout=timeout, silence=silence, on=self._on)
            return _answer({"reason": wakeup.reason, "snapshot": _state_of(wakeup.snapshot)})
        except ConnectionError:
            raise
        except Exception as error:
            return _refusal(error, self._handle.descriptor, f"MCP tool {self._handle.descriptor.object_id}.wait")


def _wait_arguments(arguments: Mapping[str, object]) -> tuple[float, float | None]:
    """照 ``_WAIT_PARAMETERS`` 读 ``timeout`` 与 ``silence``；不合格是调用方给错了参数，与命令的参数绑定失败同一类。

    FastMCP 不按 inputSchema 检查自定义工具的参数，检查在这里做。
    """

    stray = set(arguments) - {"timeout", "silence"}
    if stray:
        raise CommandArgumentsError(f"wait has no parameter {', '.join(sorted(stray))}")
    values = {name: arguments[name] for name in ("timeout", "silence") if name in arguments}
    for name, value in values.items():
        if isinstance(value, bool) or not isinstance(value, int | float) or not value > 0:
            raise CommandArgumentsError(f"wait: {name} must be a positive number of seconds")
    silence = values.get("silence")
    return float(cast(float, values.get("timeout", _WAIT_TIMEOUT_DEFAULT))), None if silence is None else float(cast(float, silence))
