"""存储的错误：原语与组合都可能抛出它们，所以住在两者都能导入的地方。"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


class StoreLockedError(RuntimeError):
    """另一个托管存储或维护操作持有这份存储的生命周期租约。

    SQLite 的普通独立连接不取得这份租约；数据库事务仍由 SQLite 自己协调。

    :ivar path: 被占用的存储路径。
    """

    def __init__(self, path: Path) -> None:
        super().__init__(f"the store {path} is held by another managed service or maintenance operation")
        self.path = path


class RelativeDestinationError(ValueError):
    """备份的目标不是绝对路径：按按钮的进程与服务是两个进程，相对路径会按服务的工作目录解释，悄悄落到别处（见 :ref:`存储对象::拷走一份`）。

    :ivar destination: 给出的路径。
    """

    def __init__(self, destination: str) -> None:
        super().__init__(f"{destination!r} is not an absolute path; the service would resolve it against its own working directory")
        self.destination = destination


class DestinationExistsError(FileExistsError):
    """备份的目标已经在了：已有的文件不覆盖，它也许正是要找回的那一份（见 :ref:`存储对象::拷走一份`）。

    :ivar destination: 已经在了的文件。
    """

    def __init__(self, destination: Path) -> None:
        super().__init__(f"{destination} already exists; a backup never overwrites a file, give another name")
        self.destination = destination


class UnknownRecordError(LookupError):
    """``records`` 要读的那份常驻记录不在：字段不是这个对象的常驻记录，或库里没有这个对象（见 :ref:`常驻与冷`）。

    写错一个对象或字段是调用者的事，所以它是声明过的拒绝，不是存储的缺陷。

    :ivar object_id: 给出的对象身份。
    :ivar field: 给出的字段名。
    """

    def __init__(self, object_id: str, field: str, why: str) -> None:
        super().__init__(f"{object_id!r}.{field}: {why}")
        self.object_id = object_id
        self.field = field


class StoreFlushError(RuntimeError):
    """几个对象的状态欠着没写下，再写一次仍写不下去（例如磁盘满了）。

    存储离开时把它交给关门的人，存储对象这时已经结束，
    它的 ``failure`` 没有人读得到（见 :ref:`persistence-store-object` 的“存储对象自己也是一个活对象”）；``Storage.load``
    要接着的那一生最终状态还欠着时，也以它拒绝，不交回旧行（同一篇的“恢复”）。

    ``__cause__`` 是那一次写入的异常。

    :ivar path: 库文件。
    :ivar object_ids: 没写下的对象身份，去重、排好序。
    """

    def __init__(self, path: Path, object_ids: Iterable[str]) -> None:
        self.path = path
        self.object_ids = tuple(sorted(set(object_ids)))
        super().__init__(f"could not flush store {path}; unwritten objects: {', '.join(map(repr, self.object_ids))}")


class StoreOutOfDateError(RuntimeError):
    """已有的库不在迁移脚本的最新版，存储拒绝开门；迁不迁由人决定（见 :ref:`跨版本：库活过程序的版本`）。

    :ivar path: 库文件。
    :ivar revision: 库里记着的版本。
    :ivar head: 迁移脚本的最新版。
    :ivar newer: 库比代码新：它的版本不在这份代码的迁移脚本里，已经被更新的代码升过。
    """

    def __init__(self, path: Path, revision: str, head: str, *, newer: bool) -> None:
        if newer:
            roads = "the database is newer than this code. Go back: use the newer code, or downgrade the database with it, or restore the backup taken before its upgrade"
        else:
            roads = (
                "the database is older than this code. Go back: check out the version of the code that matches it; "
                "or go forward: review the migration scripts, then upgrade the database (the upgrade backs up the file first)"
            )
        super().__init__(f"the store {path} is at revision {revision}, the migrations' head is {head}: {roads}")
        self.path = path
        self.revision = revision
        self.head = head
        self.newer = newer


class StoreUnversionedError(RuntimeError):
    """库里已经有表，却没有版本记录：它是已有的库，不是空库，存储拒绝开门、也不迁移它（见 :ref:`跨版本：库活过程序的版本` 的“没有版本记录的已有库”）。

    常见于应用早先自己 ``CREATE TABLE IF NOT EXISTS`` 建过的表，后来交给了存储说明。旧表是不是某一版迁移建出来的样子，
    只有人能判断：是，就 ``stamp`` 到那一版再开门；不是，换一个位置开一份新库。

    :ivar path: 库文件。
    :ivar tables: 库里已有的表，排好序（不含 SQLite 自己的表）。
    """

    def __init__(self, path: Path, tables: Iterable[str]) -> None:
        self.path = path
        self.tables = tuple(sorted(tables))
        super().__init__(
            f"the store {path} already has tables ({', '.join(self.tables)}) but no migration revision recorded, so it is not an empty database: "
            "open a new database at another path; or, if those tables are exactly what a migration revision creates, stamp the database "
            "to that revision (python -m hypermorph.store stamp module:name [revision]), then open or upgrade it as usual"
        )
