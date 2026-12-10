"""档案：跑完的任务住在一张关系表里，表的形状与迁移归托管（:ref:`托管：会吐流的东西交给一位管家` 的“档案”）。

持久化是托管的一部分：编号不重用、被杀的标成中断、落地的全文拿得回，说的都是活过进程。档案是按查询组织的关系表——按管家与
任务取一件、按组列、按时间排，人也会拿 ``sqlite3`` 直接查——所以写成 SQLAlchemy Core 的 ``Table``，交给存储说明
（:ref:`应用自己的表`）：开库、托管租约、版本核对与迁移都是存储这一层的。改表的是这个包，迁移目录也随它
分发；应用只给档案的路径。

一行按“管家、任务”认：每位小管家都从自己的 ``task-1`` 往下发号，管家的身份是路径（``steward/task-3``）。档案在活对象之外，
两边之间没有原子性，档案是跑完那部分的权威：开门时还写着飞行中的标成中断，编号接着最大的往下发，``recent`` 从最近落地的
几行重建。

方法都是同步的，托管与管家的只读命令放到线程里调。``open_database`` 交出的引擎只有一条连接（``StaticPool``），几件飞行
在各自的工作线程里写、只读命令同时在读，所以一把线程锁串行使用它。
"""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, Column, Engine, Float, Index, Integer, MetaData, Table, Text, func, or_, select, update
from sqlalchemy.engine import Row

from hypermorph.store import StoreSpec, open_database

from .hosting import Detail, Ending, Landed, Record, excerpt

_TASK_PREFIX = "task-"

#: 档案的表结构：一张 ``flight`` 表。改它就在 ``migrations`` 里写一份迁移（:ref:`跨版本：库活过程序的版本`）。
ARCHIVE = MetaData()

flight = Table(
    "flight",
    ARCHIVE,
    Column("steward", Text, primary_key=True),
    Column("task", Text, primary_key=True),
    # 编号按数字排序与续号，不按字符串（task-10 排在 task-9 之后）。
    Column("number", Integer, nullable=False),
    # group 是 SQL 的保留字，列名写短。
    Column("grp", Text, nullable=False),
    Column("business", Text, nullable=False),
    Column("params", JSON, nullable=False),
    Column("ending", Text, nullable=False),
    Column("streams", JSON, nullable=False, server_default="{}"),
    Column("latest", Text),
    Column("log", JSON, nullable=False, server_default="[]"),
    Column("now", JSON(none_as_null=True)),
    Column("version", Integer),
    Column("settings", JSON(none_as_null=True)),
    Column("error", Text),
    Column("started", Float, nullable=False),
    Column("ended", Float),
    Index("flight_by_steward", "steward", "number"),
)

MIGRATIONS = Path(__file__).with_name("migrations")


def archive_spec(path: Path) -> StoreSpec:
    """一份档案的存储说明：路径由应用给，表与迁移归托管。"""

    return StoreSpec(path, (), MIGRATIONS, tables=(flight,))


@asynccontextmanager
async def open_archive(path: Path) -> AsyncIterator[Archive]:
    """开一份档案：认领托管租约、把库带到最新（空库由迁移建表），交出 :class:`Archive`；退出时关闭引擎、放下租约。

    开档案的是应用：档案借给托管，托管不开也不关它（:func:`~hypermorph.hosting.application.host`）。

    :raises hypermorph.store.StoreLockedError: 另一个服务正开着同一份档案。
    :raises hypermorph.store.StoreOutOfDateError: 已有的档案不在迁移脚本的最新版：照 :ref:`跨版本：库活过程序的版本` 升级。
    """

    async with open_database(archive_spec(path)) as engine:
        yield Archive(engine, path)


class Archive:
    """一份打开着的档案；几位管家（大管家与它托管在同一个 Runtime 里的小管家）共用一份。"""

    def __init__(self, engine: Engine, path: Path) -> None:
        self._engine = engine
        self._lock = threading.Lock()
        self.path = path

    def last_issued(self, steward: str) -> int:
        """这位管家发过的最大任务序号；还没有时为 0。"""

        with self._lock, self._engine.connect() as connection:
            return int(connection.execute(select(func.coalesce(func.max(flight.c.number), 0)).where(flight.c.steward == steward)).scalar_one())

    def begin(self, steward: str, task: str, *, group: str, business: str, params: Mapping[str, Any], started: float) -> None:
        """写下一行“飞行中”：接线之前写，死在飞行途中的，下次开门认得出来。"""

        with self._lock, self._engine.begin() as connection:
            connection.execute(flight.insert().values(steward=steward, task=task, number=_number(task), grp=group, business=business, params=dict(params), ending="flying", started=started))

    def land(
        self,
        steward: str,
        task: str,
        *,
        ending: Ending,
        streams: Mapping[str, str],
        latest: str | None,
        log: list[str],
        now: object,
        version: int | None,
        settings: Mapping[str, Any] | None,
        error: str | None,
        ended: float,
    ) -> None:
        """写下一件的结局、各条输出的全文、最后长的是哪一条、日志、最后一版此刻与它用的那一版配置（秘密只有末四位）。"""

        with self._lock, self._engine.begin() as connection:
            connection.execute(
                update(flight)
                .where(flight.c.steward == steward, flight.c.task == task)
                .values(
                    ending=ending,
                    streams=dict(streams),
                    latest=latest,
                    log=list(log),
                    now=now,
                    version=version,
                    settings=None if settings is None else dict(settings),
                    error=error,
                    ended=ended,
                )
            )

    def interrupt(self, steward: str, *, ended: float) -> int:
        """这位管家与它路径下的小管家还写着飞行中的，标成中断：它们的管家不在了。交回标了几行。"""

        path = _escape(steward) + "/%"
        with self._lock, self._engine.begin() as connection:
            result = connection.execute(update(flight).where(flight.c.ending == "flying", or_(flight.c.steward == steward, flight.c.steward.like(path, escape="\\"))).values(ending="interrupted", ended=ended))
            return result.rowcount

    def recent(self, steward: str, limit: int, group: str | None = None) -> list[Landed]:
        """最近落地的几件，旧的在前：开门时重建管家的 ``recent``，钉一组时取这一组的。"""

        query = select(flight.c.task, flight.c.grp, flight.c.business, flight.c.ending, flight.c.streams, flight.c.latest, flight.c.error).where(flight.c.steward == steward, flight.c.ending != "flying")
        if group is not None:
            query = query.where(flight.c.grp == group)
        query = query.order_by(flight.c.ended.desc(), flight.c.number.desc()).limit(limit)
        with self._lock, self._engine.connect() as connection:
            rows = connection.execute(query).all()
        return [Landed(id=task, group=grp, business=business, ending=ending, excerpt=excerpt(streams, latest), error=error) for task, grp, business, ending, streams, latest, error in reversed(rows)]

    def detail(self, steward: str, task: str) -> Detail | None:
        """一件的那一行加各条输出的全文与日志；没有这一件时为 None。"""

        with self._lock, self._engine.connect() as connection:
            row = connection.execute(select(*_RECORD, flight.c.streams, flight.c.log).where(flight.c.steward == steward, flight.c.task == task)).first()
        if row is None:
            return None
        record = _record(row)
        return Detail(
            id=record["id"],
            group=record["group"],
            business=record["business"],
            params=record["params"],
            ending=record["ending"],
            phase=None,
            streams=row.streams,
            log=row.log,
            now=record["now"],
            version=record["version"],
            settings=record["settings"],
            error=record["error"],
        )

    def history(self, steward: str, group: str | None, limit: int) -> list[Record]:
        """最近的几行，新的在前，不带全文与日志；给了组时只列这一组。"""

        query = select(*_RECORD).where(flight.c.steward == steward)
        if group is not None:
            query = query.where(flight.c.grp == group)
        query = query.order_by(flight.c.number.desc()).limit(limit)
        with self._lock, self._engine.connect() as connection:
            return [_record(row) for row in connection.execute(query)]

    def records(self, steward: str) -> StewardRecords:
        """这位管家在档案里的那几行，交给管家的只读命令。"""

        return StewardRecords(self, steward)


class StewardRecords:
    """绑上管家身份的档案：:class:`~hypermorph.hosting.hosting.Records` 的样子。"""

    def __init__(self, archive: Archive, steward: str) -> None:
        self._archive = archive
        self._steward = steward

    def detail(self, task_id: str) -> Detail | None:
        return self._archive.detail(self._steward, task_id)

    def history(self, group: str | None, limit: int) -> list[Record]:
        return self._archive.history(self._steward, group, limit)

    def recent(self, group: str | None, limit: int) -> list[Landed]:
        return self._archive.recent(self._steward, limit, group)


_RECORD = (
    flight.c.task,
    flight.c.grp,
    flight.c.business,
    flight.c.params,
    flight.c.ending,
    flight.c.version,
    flight.c.settings,
    flight.c.now,
    flight.c.error,
    flight.c.started,
    flight.c.ended,
)


def _record(row: Row[*tuple[Any, ...]]) -> Record:
    return Record(
        id=row.task,
        group=row.grp,
        business=row.business,
        params=row.params,
        ending=row.ending,
        version=row.version,
        settings=row.settings,
        now=row.now,
        error=row.error,
        started=row.started,
        ended=row.ended,
    )


def _number(task: str) -> int:
    return int(task.removeprefix(_TASK_PREFIX))


def _escape(steward: str) -> str:
    # 路径里的 % 与 _ 是 LIKE 的通配符；按字面匹配“这位管家路径下的”。
    return steward.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
