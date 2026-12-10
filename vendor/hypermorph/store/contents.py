"""库里的行引用了哪些内容（:ref:`二进制的值：大的挪到行外`）：回收问存储要它，备份照它带上字节。

存储对象的回收持有者在它自己的事务里读，命令行备份在服务没开时读，都是这一份。行里的值是线上形状（JSON 列读出来的
样子），照字段的 schema 认出引用（:mod:`hypermorph.content.references`）。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import sqlalchemy
from sqlalchemy import Connection, Engine

from hypermorph.content.references import carries_content, references
from hypermorph.objects.descriptors import FieldDescriptor
from hypermorph.objects.live import LiveObject
from hypermorph.objects.reflection import describe_type

from .projection import resident_table_name, table_name, table_projection


def content_fields(cls: type[LiveObject], *, durable: bool = False) -> tuple[FieldDescriptor, ...]:
    """一个类里留存的、引用着内容的字段；``durable`` 时只要声明了活过断电的。"""

    descriptor = describe_type(cls)
    definitions = descriptor.schema_definitions or {}
    return tuple(item for item in descriptor.fields if item.kept is not None and (not durable or item.kept.survives == "power") and carries_content(item.value_schema, definitions))


def row_references(cls: type[LiveObject], parent: Mapping[str, object], entries: Mapping[str, Iterable[object]], *, durable: bool = False) -> set[str]:
    """一行（父表的值与常驻字段的条目，都是线上形状）引用的内容。"""

    definitions = describe_type(cls).schema_definitions or {}
    found: set[str] = set()
    for item in content_fields(cls, durable=durable):
        value = list(entries.get(item.name, ())) if item.resident is not None else parent.get(item.name)
        found |= references(item.value_schema, value, definitions)
    return found


def referenced_contents(engine: Engine, classes: tuple[type[LiveObject], ...]) -> set[str]:
    """读出这份存储当前引用的内容。"""

    with engine.connect() as connection:
        return references_in_view(connection, classes)


def references_in_view(connection: Connection, classes: tuple[type[LiveObject], ...]) -> set[str]:
    """给定读取视图中每一行（含常驻字段子表）引用的内容。"""

    tables = table_projection(*classes)
    found: set[str] = set()
    for cls in classes:
        definitions = describe_type(cls).schema_definitions or {}
        for item in content_fields(cls):
            if item.resident is None:
                column = tables.tables[table_name(cls)].c[item.name]
                found |= _column_references(connection, column, item, definitions, wrap=False)
            else:
                # 子表一条一行，字段的 schema 说的是整份列表：每一条当作只有它一项的列表认。
                column = tables.tables[resident_table_name(cls, item.name)].c.value
                found |= _column_references(connection, column, item, definitions, wrap=True)
    return found


def _column_references(connection: Connection, column: sqlalchemy.Column[Any], item: FieldDescriptor, definitions: Mapping[str, Any], *, wrap: bool) -> set[str]:
    found: set[str] = set()
    for value in connection.execute(sqlalchemy.select(column)).scalars():
        found |= references(item.value_schema, [value] if wrap else value, definitions)
    return found
