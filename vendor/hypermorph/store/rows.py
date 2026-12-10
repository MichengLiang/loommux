"""一行与状态的互转：写时先检查、再按线上形状编码，读时按字段注解解析。

写进库的是 Snapshot 交给客户端的同一种形状；读回走打开对象时检查初始状态的同一个解析器
（:func:`~hypermorph.objects.public_values.parse`）：恢复是一次打开，不多开一个口子。dataclass、TypedDict
还原成领域类型，日期时间与枚举还原成原来的类型，约束照常检查。写之前用 Runtime 提交时检查状态的同一个函数检查
要写的字段，所以写下的每一行都读得回来。推导见 :ref:`表是留存字段的投影` 的“一行与状态”。
"""

from __future__ import annotations

from collections.abc import Mapping

import sqlalchemy
from sqlalchemy import Engine

from hypermorph.commands import ObjectId
from hypermorph.objects.descriptors import FieldDescriptor, ObjectDescriptor
from hypermorph.objects.live import LiveObject
from hypermorph.objects.public_values import PublicValueError, check_state, explained, parse, public_annotation, wire_value
from hypermorph.objects.reflection import describe_type

from .projection import resident_table_name, table_name, table_projection


def encode_row(descriptor: ObjectDescriptor, object_id: ObjectId, state: Mapping[str, object]) -> dict[str, object]:
    """把一份状态里留存的字段编码成父表的一行；常驻字段不在其中，由子表逐条写。

    编码之前按字段注解检查这些字段，与 Runtime 提交时的检查是同一个函数、同一句话。自己坐写者位置的对象在方法里、
    提交之前写库，没有这一步，违反约束的值会先落盘、之后读不回来（:ref:`persistence-store-object` 的“回答之前要在
    盘上的事实”）；存储对象写的是已经提交的状态，检查照样通过。

    :raises PublicValueError: 某个留存字段不满足注解或缺失，``execution`` 阶段、未提交。
    """

    check_state(descriptor.fields, state, frozenset(field.name for field in descriptor.fields if field.kept is not None and field.resident is None))
    row: dict[str, object] = {"object_id": object_id}
    for field in descriptor.fields:
        if field.kept is not None and field.resident is None:
            row[field.name] = wire_value(state[field.name])
    return row


def decode_row(descriptor: ObjectDescriptor, row: Mapping[str, object]) -> dict[str, object]:
    """把父表的一行按字段注解解析成留存字段的值；常驻字段不在其中。

    :raises PublicValueError: 某个值不满足字段注解（``input`` 阶段，与打开时初始状态不合格相同）。
    """

    return {field.name: _parse(descriptor, field, row[field.name]) for field in descriptor.fields if field.kept is not None and field.resident is None}


def read_row(engine: Engine, cls: type[LiveObject], object_id: ObjectId) -> dict[str, object] | None:
    """读回一个对象留存下来的值：父表的一行，加上每个常驻字段子表里最后 ``last`` 条。

    同步的数据库调用；在异步代码里经 ``anyio.to_thread`` 调用。存储对象恢复时用它，自己坐写者位置的对象也用它。

    :returns: 留存字段到值；库里没有这个身份时为 ``None``。
    :raises PublicValueError: 读回的值不满足字段注解。
    """

    descriptor = describe_type(cls)
    tables = table_projection(cls)
    parent = tables.tables[table_name(cls)]
    with engine.connect() as connection:
        row = connection.execute(sqlalchemy.select(parent).where(parent.c.object_id == object_id)).mappings().first()
        if row is None:
            return None
        values = decode_row(descriptor, dict(row))
        for field in descriptor.fields:
            if field.kept is None or field.resident is None:
                continue
            entries = tables.tables[resident_table_name(cls, field.name)]
            latest = sqlalchemy.select(entries.c.value).where(entries.c.object_id == object_id).order_by(entries.c.seq.desc()).limit(field.resident.last)
            # 取最后 last 条再按追加的先后排回来：内存里只留这一段，更早的在盘上。
            values[field.name] = _parse(descriptor, field, list(reversed(connection.execute(latest).scalars().all())))
    return values


def _parse(descriptor: ObjectDescriptor, field: FieldDescriptor, value: object) -> object:
    try:
        return parse(public_annotation(field.type_hint, field.metadata), value)
    except ValueError as error:
        raise PublicValueError(f"stored {descriptor.name}.{field.name}: {explained(error)}", phase="input", committed=False) from error
