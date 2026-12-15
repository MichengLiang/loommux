"""``/openapi.json`` 从 Runtime 当下的描述现生成：协议入口照旧，每个开着的对象一组、每条命令一个操作。

读者是临时用裸 HTTP 调试的人，在 ``/docs`` 里点 Try it out 或者照着写 curl；生成的客户端不读这份文档，它们读描述。
为什么每条命令一条路由、署名为什么在查询参数里，见 :ref:`裸 HTTP：/docs 也从描述生成`。对象会开会关，所以文档不缓存，
每次请求重新生成；守卫此刻放不放行、``OptionsFrom`` 此刻能取哪些值是活的，不写进来。
"""

import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any, cast
from urllib.parse import quote

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel

from hypermorph.objects.descriptors import CommandDescriptor, ObjectDescriptor
from hypermorph.objects.help import command_help
from hypermorph.protocol.codec import snapshot_schema, value_schema
from hypermorph.protocol.models import CommandMessage, ErrorMessage, WatchedObjects
from hypermorph.runtime import Runtime, RuntimeClosedError
from hypermorph.runtime.arguments import arguments_schema

PROTOCOL = "协议"


class ErrorEnvelope(BaseModel):
    """失败时的回答：``error`` 是公开错误，``detail`` 是给人读的一句。只用来写 OpenAPI，线上由 ``error_payload`` 生成。"""

    detail: str
    error: ErrorMessage


ERRORS = {
    400: "请求不成立：信封或请求体不合格、参数绑定失败或参数不合注解",
    404: "对象或命令不存在",
    409: "守卫此刻不放行，原因在 error.message",
    422: "领域声明过的错误",
    500: "缺陷：没声明过的失败、交付的值不合注解，或 Runtime 被误用",
    503: "Runtime 已经关闭",
}


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """FastAPI 路由的 ``responses``：这几个状态码都回错误信封。"""

    return {status: {"model": ErrorEnvelope, "description": ERRORS[status]} for status in statuses}


# 协议的命令入口与声明入口由处理函数自己读请求体（不合格的一律 400，带错误信封），请求体的 schema 只写进文档。
# 模型自己的 $defs 里“#/$defs/X”在 OpenAPI 文档里会落到文档根，所以模型连同它的共享定义放进组件，请求体只引用它。
_BODIES: tuple[type[BaseModel], ...] = (CommandMessage, WatchedObjects)


def _body(model: type[BaseModel]) -> dict[str, Any]:
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}}}}


COMMAND_BODY = _body(CommandMessage)
WATCH_BODY = _body(WatchedObjects)


def _protocol_components(schemas: dict[str, Any]) -> None:
    for model in _BODIES:
        schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
        for name, definition in schema.pop("$defs", {}).items():
            schemas.setdefault(name, definition)
        schemas[model.__name__] = schema


def live_openapi(app: FastAPI, runtime: Runtime) -> Callable[[], dict[str, Any]]:
    """交给 ``app.openapi`` 的函数：每次调用都从路由与 Runtime 当下的对象生成整份文档。

    ``servers`` 取调用那一刻的 ``app.servers``：FastAPI 的 ``/openapi.json`` 处理器在调用之前按挂载点（``root_path``）
    补进去，嵌在别人宿主的子路径下时，Try it out 照样打到对的地址。
    """

    def document() -> dict[str, Any]:
        base = get_openapi(
            title=app.title,
            version=app.version,
            openapi_version=app.openapi_version,
            description=app.description,
            routes=app.routes,
            servers=app.servers or None,
        )
        _protocol_components(base.setdefault("components", {}).setdefault("schemas", {}))
        try:
            descriptors = runtime.objects()
        except RuntimeClosedError:
            descriptors = ()
        return with_objects(base, descriptors)

    return document


def with_objects(document: dict[str, Any], descriptors: Iterable[ObjectDescriptor]) -> dict[str, Any]:
    """把这些对象的命令与 Snapshot 加进一份只有协议入口的文档；对象一组在前，协议一组在后。"""

    schemas: dict[str, Any] = document.setdefault("components", {}).setdefault("schemas", {})
    keys = _ClassKeys(schemas)
    object_paths: dict[str, Any] = {}
    tags = []
    # 同类的对象排在一起，读的人按类认出它们共用同一组命令。
    for descriptor in sorted(descriptors, key=lambda item: (item.module, item.qualname, item.object_id or "")):
        object_id = descriptor.object_id
        # 浏览器把路径里的 . 与 ..（编码了也一样）当作点段，Try it out 到不了；curl 照样到得了。
        if object_id is None or object_id in {".", ".."}:
            continue
        key = keys.of(descriptor)
        tags.append({"name": object_id, "description": _tag_description(descriptor)})
        # 路径里的身份全部百分号编码：读的人会把它复制进 curl，URL 里的原样中文服务器会拒绝。
        base = f"/objects/{quote(object_id, safe='')}"
        object_paths[f"{base}/snapshot"] = {"get": _snapshot_operation(descriptor, key)}
        object_paths[f"{base}/wait"] = {"get": _wait_operation(descriptor, key)}
        for command in descriptor.commands:
            object_paths[f"{base}/commands/{quote(command.name, safe='')}"] = {"post": _command_operation(descriptor, command, key)}
    document["paths"] = {**object_paths, **document.get("paths", {})}
    document["tags"] = [*tags, {"name": PROTOCOL, "description": "生成的客户端用的协议入口；对象与命令写在信封里"}]
    return document


class _ClassKeys:
    """每个类在 ``components/schemas`` 里的前缀，与它的共享定义；同类的实例共用一份。"""

    def __init__(self, schemas: dict[str, Any]) -> None:
        self._schemas = schemas
        self._keys: dict[tuple[str, str], str] = {}

    def of(self, descriptor: ObjectDescriptor) -> str:
        identity = (descriptor.module, descriptor.qualname)
        if identity in self._keys:
            return self._keys[identity]
        # 组件名只许 [A-Za-z0-9._-]：<locals>、中文类名都要换掉；换完撞了就编号。
        stem = _component_name(f"{descriptor.module}.{descriptor.qualname}")
        key, number = stem, 1
        while key in self._keys.values():
            number += 1
            key = f"{stem}_{number}"
        self._keys[identity] = key
        for name, schema in (descriptor.schema_definitions or {}).items():
            self._schemas[f"{key}.{_component_name(name)}"] = _rewritten(schema, key)
        return key


def _component_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


def _rewritten(schema: Mapping[str, Any] | None, key: str) -> dict[str, Any]:
    """描述里的 ``#/$defs/X`` 在 OpenAPI 文档里会落到文档根，改指向这个类在组件里的那一份。"""

    return cast(dict[str, Any], _rewrite(schema or {}, key))


def _rewrite(schema: object, key: str) -> object:
    if isinstance(schema, Mapping):
        return {
            name: f"#/components/schemas/{key}.{_component_name(value.removeprefix('#/$defs/'))}" if name == "$ref" and isinstance(value, str) and value.startswith("#/$defs/") else _rewrite(value, key)
            for name, value in cast(Mapping[str, object], schema).items()
        }
    if isinstance(schema, list):
        return [_rewrite(item, key) for item in schema]
    return schema


def _tag_description(descriptor: ObjectDescriptor) -> str:
    # 分组的说明是类说明的全文；字段上的话不写进来：/docs 把它当 Markdown 排，缩进的字段节会被并成一行，字段另有 schema 说明。
    origin = f"{descriptor.name}（{descriptor.module}.{descriptor.qualname}）"
    return f"{origin}：{descriptor.docstring}" if descriptor.docstring else origin


def _errors(*statuses: int) -> dict[str, Any]:
    envelope = {"$ref": "#/components/schemas/ErrorEnvelope"}
    return {str(status): {"description": ERRORS[status], "content": {"application/json": {"schema": envelope}}} for status in statuses}


def _command_operation(descriptor: ObjectDescriptor, command: CommandDescriptor, key: str) -> dict[str, Any]:
    summary = command.description or command.name
    operation: dict[str, Any] = {
        "tags": [descriptor.object_id],
        "summary": f"撤不回来：{summary}" if command.irreversible else summary,
        # 与 help 给模型的是同一段：方法说明、取值约束、改动的字段、撤不回来、谁按的。
        "description": command_help(command, descriptor.schema_definitions),
        "responses": {
            "200": {
                "description": "命令的业务值",
                "content": {"application/json": {"schema": value_schema(command, lambda schema: _rewritten(schema, key))}},
            },
            **_errors(400, 404, 409, 422, 500, 503),
        },
    }
    if command.parameters:
        body = arguments_schema(command, lambda schema: _rewritten(schema, key))
        operation["requestBody"] = {"required": bool(body["required"]), "content": {"application/json": {"schema": body}}}
    if command.caller is not None:
        operation["parameters"] = [
            {
                "name": "caller",
                "in": "query",
                "required": command.caller.required,
                "description": "这次请求背后是谁，这条命令记下它；中文名照 URL 的规矩百分号编码（Swagger 替你编，curl 用 --url-query）",
                "schema": _rewritten(command.caller.value_schema, key),
            }
        ]
    return operation


def _snapshot_operation(descriptor: ObjectDescriptor, key: str) -> dict[str, Any]:
    snapshot = snapshot_schema(descriptor, lambda schema: _rewritten(schema, key))
    return {
        "tags": [descriptor.object_id],
        "summary": "此刻的 Snapshot",
        "responses": {
            "200": {"description": "完整当前状态、版本与不可用表", "content": {"application/json": {"schema": snapshot}}},
            **_errors(404, 503),
        },
    }


def _wait_operation(descriptor: ObjectDescriptor, key: str) -> dict[str, Any]:
    # 长轮询给手里没有客户端的读者：/docs 里与快照、命令排在同一组，照着它就找得到（docs/reference/http-protocol.rst 的长轮询）。
    snapshot = snapshot_schema(descriptor, lambda schema: _rewritten(schema, key))
    answer = {
        "type": "object",
        "required": ["reason", "cursor", "snapshot"],
        "properties": {
            "reason": {"type": "string", "enum": ["changed", "ended", "timeout"]},
            "cursor": {"type": "string", "description": "这一份的游标；下一次原样交给 after"},
            "snapshot": snapshot,
        },
    }
    return {
        "tags": [descriptor.object_id],
        "summary": "等到出现没见过的一份、对象结束或到点（长轮询）",
        "parameters": [
            {"name": "after", "in": "query", "required": False, "schema": {"type": "string"}, "description": "上一次拿到的 cursor；不带就当场交回此刻"},
            {
                "name": "timeout",
                "in": "query",
                "required": False,
                "schema": {"type": "number", "exclusiveMinimum": 0, "maximum": 600, "default": 60},
                "description": "最多等多少秒",
            },
        ],
        "responses": {
            "200": {"description": "醒来的原因、这一份的游标与 Snapshot", "content": {"application/json": {"schema": answer}}},
            **_errors(400, 404, 503),
        },
    }
