"""表是留存字段的投影：从显式给出的活对象类投出 SQLAlchemy Core 的 ``MetaData``。

领域类是源，表是影，与 ``python_projection``、``typescript_projection`` 同一族。列类型读字段描述里的
JSON Schema（值交出时的序列化形状），不读 Python 类型：表与线上描述说的是同一件事，规则只有一张表。
推导见 :ref:`表是留存字段的投影`。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import sqlalchemy
from sqlalchemy.types import TypeEngine

from hypermorph.objects.live import LiveObject
from hypermorph.objects.reflection import describe_type

_WORD_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_DEFINITION = "#/$defs/"


def table_name(cls: type[LiveObject]) -> str:
    """类名的 snake_case：``PracticeRoom`` 是 ``practice_room``。类改了名，表也就改了名，交给迁移脚本。"""

    return _WORD_BOUNDARY.sub("_", cls.__name__).lower()


def resolve(schema: Mapping[str, Any], defs: Mapping[str, Any]) -> Mapping[str, Any]:
    """顺着 ``#/$defs/…`` 解开 ``$ref``；不是 ``$ref`` 的原样交回。

    有名字的类型（PEP 695 的 ``type`` 别名、枚举、dataclass）在对象描述里只定义一次，字段用 ``$ref`` 指向它；
    不解开，带约束的整数与枚举都会落成 ``JSON`` 列。

    :param defs: 对象描述的 ``schema_definitions``。
    """

    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith(_DEFINITION):
        return resolve(defs[reference.removeprefix(_DEFINITION)], defs)
    return schema


def column_type(schema: Mapping[str, Any], defs: Mapping[str, Any]) -> tuple[TypeEngine[Any], bool]:
    """按 JSON Schema 选列类型，返回 ``(类型, 可否为空)``；``$ref`` 先解开。

    恰好一种标量（另可有 ``null`` 一支）成对应的列；其余（对象、数组、多分支、不限类型）整份存成 ``JSON``。
    ``JSON`` 列用 ``none_as_null=True``：SQLAlchemy 默认把 Python 的 ``None`` 存成文本 ``'null'``，这里要的是 SQL 的
    ``NULL``。
    """

    schema = resolve(schema, defs)
    branches = [resolve(branch, defs) for branch in schema.get("anyOf", [schema])]
    nullable = any(branch.get("type") == "null" for branch in branches)
    rest = [branch for branch in branches if branch.get("type") != "null"]
    if len(rest) == 1:
        match rest[0].get("type"):
            case "integer":
                return sqlalchemy.Integer(), nullable
            case "number":
                return sqlalchemy.Float(), nullable
            case "boolean":
                return sqlalchemy.Boolean(), nullable
            case "string":
                return sqlalchemy.Text(), nullable
    return sqlalchemy.JSON(none_as_null=True), nullable


def resident_table_name(cls: type[LiveObject], field: str) -> str:
    """常驻字段的子表：``<表名>__<字段名>``。"""

    return f"{table_name(cls)}__{field}"


def table_projection(*classes: type[LiveObject]) -> sqlalchemy.MetaData:
    """把几个活对象类里声明了留存的字段投影成表结构。

    每个类一张表，主键 ``object_id``，其后每个留存字段一列；常驻字段不在父表里，单独一张子表，主键
    ``(object_id, seq)``。表里不放版本号：版本属于这一次打开。子表不用外键：Alembic 在 SQLite 上改表要先关掉
    外键约束，一个对象的行与它子表里的行由存储对象在同一个事务里一起写、一起删。约束与说明不投进库：
    它们住在注解与对象描述里，Runtime 在三个口子上检查。

    接收显式给出的类，不扫描运行中的对象：表结构要在运行之前生成，交给迁移去比较。

    :raises ValueError: 两个类推出同一个表名，写明是哪两个类。
    """

    tables = sqlalchemy.MetaData()
    owners: dict[str, type[LiveObject]] = {}
    for cls in classes:
        name = table_name(cls)
        if name in owners:
            raise ValueError(f"{owners[name].__qualname__} and {cls.__qualname__} both project to table {name!r}")
        owners[name] = cls
        columns = [sqlalchemy.Column("object_id", sqlalchemy.Text, primary_key=True, nullable=False)]
        descriptor = describe_type(cls)
        defs = descriptor.schema_definitions or {}
        for field in descriptor.fields:
            if field.kept is None:
                continue
            schema = field.value_schema or {}
            if field.resident is not None:
                item_type, item_nullable = column_type(resolve(schema, defs)["items"], defs)
                sqlalchemy.Table(
                    resident_table_name(cls, field.name),
                    tables,
                    sqlalchemy.Column("object_id", sqlalchemy.Text, primary_key=True, nullable=False),
                    sqlalchemy.Column("seq", sqlalchemy.Integer, primary_key=True, nullable=False, autoincrement=False),
                    sqlalchemy.Column("value", item_type, nullable=item_nullable),
                )
                continue
            column, nullable = column_type(schema, defs)
            columns.append(sqlalchemy.Column(field.name, column, nullable=nullable))
        sqlalchemy.Table(name, tables, *columns)
    return tables


def survives_power(*classes: type[LiveObject]) -> bool:
    """这几个类里有没有字段要活过断电（``Kept(survives="power")``）：引擎的 ``synchronous`` 由它推出。"""

    return any(field.kept is not None and field.kept.survives == "power" for cls in classes for field in describe_type(cls).fields)
