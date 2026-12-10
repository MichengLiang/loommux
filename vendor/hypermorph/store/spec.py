"""一份存储的说明：库放在哪里、管哪几个类与哪几张应用自己的表、迁移脚本在哪里。

开门（:func:`~hypermorph.store.database.open_database`）与迁移（:mod:`hypermorph.store.alembic`）都认这一份，
它只写一处，写在应用模块里（见 :ref:`跨版本：库活过程序的版本` 的“存储说明：只写一处”）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import MetaData, Table

from hypermorph.objects.live import LiveObject

from .projection import table_projection


@dataclass(frozen=True)
class StoreSpec:
    """一份存储：库放在哪里、管哪几个类与哪几张应用自己的表、迁移脚本在哪里。

    :ivar path: 库文件的路径，由应用手写。
    :ivar classes: 归这份存储管的类；表结构由它们投出（``table_projection(*classes)``）。
    :ivar migrations: 迁移目录，里面是 ``env.py``、``script.py.mako`` 与 ``versions/``，随应用提交。
    :ivar tables: 应用按查询组织的关系表，用 SQLAlchemy Core 写成（:ref:`应用自己的表`）。它们与投影
        出来的表一起建表、核对版本与迁移；存储对象不写它们，由应用自己写。
    """

    path: Path
    classes: tuple[type[LiveObject], ...]
    migrations: Path
    tables: tuple[Table, ...] = field(default=())

    def metadata(self) -> MetaData:
        """这份存储的表结构：投影出来的表加上应用自己的表，开库、``revision`` 与 ``check`` 认的都是这一份。

        应用自己的表拷进同一份 ``MetaData``（``Table.to_metadata``），原来的那张不动。

        :raises ValueError: 应用自己的表与投影出来的表、或彼此同名：两份形状会各说各的。
        """

        metadata = table_projection(*self.classes)
        for table in self.tables:
            if table.name in metadata.tables:
                raise ValueError(f"table {table.name!r} is defined twice in the store at {self.path}; give the application's table another name")
            table.to_metadata(metadata)
        return metadata
