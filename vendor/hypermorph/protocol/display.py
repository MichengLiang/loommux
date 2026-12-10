"""值在线上描述里的样子：默认值与元数据怎样写进 JSON。

线上描述（``codec``）与契约标识（``clients.contracts``）都用这一份：契约比较的是默认值
在线上的样子，两处各写一份规则时，领域描述与它往返后的线上描述会得到不同的标识
（mapping 的非字符串键就曾这样分开）。``codec`` 依赖 ``contracts`` 计算标识，这份规则
因此单独成模块，两边都能导入。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass
from datetime import date, time
from decimal import Decimal
from enum import Enum
from typing import Any, cast
from uuid import UUID

from hypermorph.objects.fields import Caller, Kept, Mark, Multiline, OptionsFrom, Resident, UpdateMode


def display_value(value: object) -> object:
    """为描述默认值和元数据提供显示值；未编码的对象使用可读表示。"""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return display_value(value.value)
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    return _display_structure(value)


def _display_structure(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): display_value(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [display_value(item) for item in value]
    if (marker := _display_marker(value)) is not None:
        return marker
    if is_dataclass(value) and not isinstance(value, type):
        return display_value({field.name: getattr(value, field.name) for field in fields(value)})
    return repr(value)


def _display_marker(value: object) -> dict[str, object] | None:
    """领域词汇以 ``kind`` 标明自己，标记以 ``mark`` 写出名字；其余 dataclass 元数据按字段展开。"""

    match value:
        case UpdateMode():
            return {"kind": "update_mode", "value": value.value}
        case OptionsFrom():
            return {"kind": "options_from", "field": value.field}
        case Multiline():
            return {"kind": "multiline"}
        case Caller():
            return {"kind": "caller"}
        case Kept():
            return {"kind": "kept", "survives": value.survives, "may_lose": value.may_lose}
        case Resident():
            return {"kind": "resident", "last": value.last}
        case Mark():
            # 与它写进 schema 的 marks 里的那一项同形：名字加字段。标记按合同是冻结的 dataclass（描述类时已检查）。
            return {"mark": type(value).__name__, **{field.name: display_value(getattr(value, field.name)) for field in fields(cast(Any, value))}}
        case _:
            return None
