"""在一个值里认出它引用了哪些内容：照描述里的 JSON Schema 走，``Content`` 的定义带 ``"format": "content"``。

回收要从状态与行推出“还有谁引用着哪份字节”（:ref:`二进制的值：大的挪到行外` 的“活多久”）。按键名猜（有个 ``sha256``
就算）会把业务里同名的字段当成引用；描述本来就说了哪里是一份内容，那个标记就是给读者认它用的。值是线上形状
（``wire_value`` 之后、或库里 JSON 列读出来的样子）。
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, cast

from hypermorph.content.values import CONTENT_FORMAT
from hypermorph.objects.public_values import carries_format


def carries_content(schema: object, definitions: Mapping[str, Any]) -> bool:
    """这份 schema（顺着 ``$ref``）里有没有一份内容；没有的字段与对象，回收不必去读。"""

    return carries_format(schema, definitions, CONTENT_FORMAT)


def references(schema: object, value: object, definitions: Mapping[str, Any]) -> set[str]:
    """``value`` 里引用的内容的摘要：schema 说是一份内容的位置上，取它的 ``sha256``。"""

    return set(_walk(schema, value, definitions))


def _walk(schema: object, value: object, definitions: Mapping[str, Any]) -> Iterator[str]:
    if not isinstance(schema, dict):
        return
    node = cast(dict[str, Any], schema)
    if isinstance(reference := node.get("$ref"), str):
        node = {**cast(dict[str, Any], definitions.get(reference.removeprefix("#/$defs/"), {})), **{k: v for k, v in node.items() if k != "$ref"}}
    if node.get("format") == CONTENT_FORMAT:
        if isinstance(value, dict) and isinstance(digest := cast(dict[str, object], value).get("sha256"), str):
            yield digest
        return
    # 可空、联合：值落在哪一支不必判断，每一支都照着走；不合那一支的形状，走下去什么都认不出。
    for branch in (*node.get("anyOf", ()), *node.get("oneOf", ()), *node.get("allOf", ())):
        yield from _walk(branch, value, definitions)
    yield from _children(node, value, definitions)


def _children(node: dict[str, Any], value: object, definitions: Mapping[str, Any]) -> Iterator[str]:
    if isinstance(value, dict):
        mapping = cast(dict[str, object], value)
        properties = cast(dict[str, object], node.get("properties", {}))
        extra = node.get("additionalProperties")
        for key, child in mapping.items():
            yield from _walk(properties.get(key, extra), child, definitions)
    elif isinstance(value, list):
        items = cast(list[object], value)
        prefix = cast(list[object], node.get("prefixItems", []))
        for index, child in enumerate(items):
            yield from _walk(prefix[index] if index < len(prefix) else node.get("items"), child, definitions)
