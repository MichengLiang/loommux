"""存储的引擎：一条连接、PRAGMA 与 SQLite 事务设置。

这些都是存储引擎那一层的话，写在存储这一侧，应用可以手写覆盖（:class:`EngineOptions`，见
:ref:`persistence-store-object` 的“开门”）。
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

import sqlalchemy
from sqlalchemy import Engine, event
from sqlalchemy.pool import StaticPool


@dataclass(frozen=True)
class EngineOptions:
    """引擎的默认，应用可以手写覆盖。

    :ivar journal_mode: SQLite 的日志模式。WAL 下提交只追加日志，写入不阻塞读。
    :ivar synchronous: ``None`` 由声明推出：有字段 ``Kept(survives="power")`` 取 ``FULL``，否则 ``NORMAL``。
        WAL 下 ``NORMAL`` 的提交活得过进程崩溃，活不过断电；``FULL`` 每次提交都等日志落到盘上。
    :ivar locking_mode: ``NORMAL`` 保留 SQLite 的常规连接访问；显式 ``EXCLUSIVE`` 会限制其他连接访问。
    :ivar timeout: 遇到其他写事务时等待的秒数，随后由 sqlite3 抛出 ``OperationalError``。
    :ivar ensure_ascii: JSON 列是否把非 ASCII 字符转义成码点；默认保留原文，人打开库读得懂。
    """

    journal_mode: str = "WAL"
    synchronous: str | None = None
    locking_mode: str = "NORMAL"
    timeout: float = 5.0
    ensure_ascii: bool = False


def make_engine(path: Path, options: EngineOptions | None = None, *, durable: bool = False) -> Engine:
    """为一个库文件建同步引擎：整份存储只有一条连接（``StaticPool``）。

    连接是 ``autocommit=False`` 的 ``sqlite3`` 连接，事务边界由 SQLAlchemy 照 DB-API 的规矩管。它在存储对象的
    事务里经 ``anyio.to_thread`` 被不同的工作线程用到，所以关掉同线程检查；对象锁保证同一时刻只有一个事务，
    使用是串行的。SQLite 在另一个写事务结束前最多等待 ``timeout`` 秒。

    SQLite 事务锁协调数据库写入；运行中的托管存储另由 sidecar lease 阻止重复服务和在线迁移。

    :param durable: 这份存储里有字段要活过断电（``synchronous`` 为 ``None`` 时由它推出）。
    """

    options = options or EngineOptions()
    synchronous = options.synchronous or ("FULL" if durable else "NORMAL")
    engine = sqlalchemy.create_engine(
        f"sqlite:///{path}",
        poolclass=StaticPool,
        connect_args={"autocommit": False, "check_same_thread": False, "timeout": options.timeout},
        json_serializer=lambda value: json.dumps(value, ensure_ascii=options.ensure_ascii),
    )

    @event.listens_for(engine, "connect")
    def set_pragmas(connection: sqlite3.Connection, _record: object) -> None:
        # PRAGMA 不能在事务里设，照 SQLAlchemy SQLite 方言页“Foreign Key Support”的写法临时切到 autocommit。
        previous = connection.autocommit
        connection.autocommit = True
        cursor = connection.cursor()
        cursor.execute(f"PRAGMA locking_mode={options.locking_mode}")
        cursor.execute(f"PRAGMA journal_mode={options.journal_mode}")
        cursor.execute(f"PRAGMA synchronous={synchronous}")
        cursor.close()
        connection.autocommit = previous

    return engine


def touch(engine: Engine) -> None:
    """Open and query the database once so path and permission errors surface at startup."""

    with engine.connect() as connection:
        connection.exec_driver_sql("SELECT 1")


def copy_database(connection: sqlite3.Connection, destination: Path) -> Path:
    """把库在这一刻的样子写成 ``destination`` 这一个独立的文件（:ref:`存储对象::拷走一份`）。

    使用 SQLite 在线备份而不是复制主文件：WAL 中尚未 checkpoint 的提交也进入备份。备份写入同目录的临时文件，再用
    ``os.link`` 把名字挂上去：目标上出现的文件总是完整的，``link`` 不替换已有的名字，所以已经在的不覆盖。目录不在就建出来。

    :param connection: 提供备份读取视图的驱动连接。
    :returns: ``destination``。
    :raises FileExistsError: ``destination`` 已经在了。
    """

    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, partial = tempfile.mkstemp(dir=destination.parent, prefix=f".{destination.name}.", suffix=".partial")
    os.close(handle)
    try:
        target = sqlite3.connect(partial, autocommit=True)
        try:
            connection.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
        finally:
            target.close()
        try:
            os.link(partial, destination)
        except FileExistsError as error:
            raise FileExistsError(f"{destination} already exists; a backup never overwrites a file, give another name") from error
    finally:
        os.unlink(partial)
    return destination
