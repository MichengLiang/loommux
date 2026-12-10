"""开一个库：认领托管服务租约、建引擎并核对版本；退出时放下租约。服务没开时拷出一份。

存储对象（``open_store``）用它开库；回答之前要已经在盘上的对象自己坐写者的位置时，也用它
（:ref:`六层各说各的话：写者的位置由谁坐`）。版本核对的两层分工见 :ref:`跨版本：库活过程序的版本` 的“两层检查，各管一层”。
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

import anyio.to_thread
from alembic import command
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine

from hypermorph.content import ContentStore
from hypermorph.objects.live import LiveObject

from .alembic import alembic_config, refuse_unversioned
from .contents import references_in_view
from .engine import EngineOptions, copy_database, make_engine, touch
from .errors import StoreOutOfDateError
from .locks import store_lease
from .projection import survives_power
from .spec import StoreSpec


@asynccontextmanager
async def open_database(spec: StoreSpec, options: EngineOptions | None = None) -> AsyncIterator[Engine]:
    """开一个库：认领托管服务租约、建引擎并核对版本；退出时关闭引擎并放下租约。

    库所在的目录不存在时先建出来：路径是应用手写的，库文件本来就由 SQLite 在第一次打开时建。数据库调用在
    工作线程里进行。

    :raises StoreLockedError: 另一托管服务或维护操作持有同一份存储租约。
    :raises StoreOutOfDateError: 已有的库不在迁移脚本的最新版。
    :raises ValueError: 迁移目录里没有迁移脚本，或有不止一个最新版（head）。
    """

    with store_lease(spec.path):
        engine = make_engine(spec.path, options, durable=survives_power(*spec.classes))
        try:
            await anyio.to_thread.run_sync(touch, engine)
            await anyio.to_thread.run_sync(bring_to_head, engine, spec)
            yield engine
        finally:
            # 不另包成组交付：SQLAlchemy 关连接时的 Exception 记日志吞掉、只传出 BaseException（pool/base.py 的
            # _close_connection），dispose 不会以清理失败遮住正文（runtime-lifecycle.rst“拥有者的退出等收尾做完”）。
            engine.dispose()


def backup_database(spec: StoreSpec, destination: Path, *, contents: Path | None = None) -> Path:
    """服务没开时拷出一份：先认领存储租约，再交给 :func:`~hypermorph.store.engine.copy_database`（:ref:`存储对象::拷走一份`）。

    只建引擎、立刻碰一次库，不走 :func:`open_database` 的版本核对：那会把空库升到最新，备份不该改库。被硬杀的进程
    留下的 ``-wal`` 现场，打开时由 SQLite 读回，照样拷全。服务开着时去按它的存储对象的 ``backup`` 命令。

    行里引用了内容仓里的字节时（:ref:`二进制的值：大的挪到行外`），只拷库读不全：要给 ``contents``（内容仓的根），字节一起拷进
    ``destination.content/``。服务没开，没有开着的内容仓可问，根只能从这一个参数来；行里引用了内容而没给它时，什么都
    不拷就拒绝。

    :param contents: 内容仓的根目录。
    :returns: ``destination``。
    :raises FileNotFoundError: 库文件不在：建引擎会悄悄建出一个空库。
    :raises FileExistsError: ``destination`` 或 ``destination.content`` 已经在了。
    :raises StoreLockedError: 运行中的托管服务正在使用这份存储。
    :raises ValueError: 行里引用了内容，却没给 ``contents``。
    """

    if not spec.path.exists():
        raise FileNotFoundError(f"there is no database at {spec.path}")
    beside = destination.with_name(f"{destination.name}.content")
    for path in (destination, beside if contents is not None else None):
        if path is not None and path.exists():
            raise FileExistsError(f"{path} already exists; a backup never overwrites, give another name")
    with store_lease(spec.path):
        engine = make_engine(spec.path)
        try:
            touch(engine)
            with engine.connect() as connection, ContentStore(contents) if contents is not None else nullcontext() as store:
                referenced = references_in_view(connection, spec.classes)
                if store is None and referenced:
                    raise ValueError(f"the rows reference {len(referenced)} contents; give the content store's root (--contents ROOT) so they go into the backup too")
                return _copy_with_contents(connection, destination, store, referenced)
        finally:
            engine.dispose()


def _copy_with_contents(
    connection: Connection,
    destination: Path,
    contents: ContentStore | None,
    referenced: set[str],
) -> Path:
    """把同一读取事务中的引用与库一并备份；复制失败时撤下已导出的副本。"""

    beside = destination.with_name(f"{destination.name}.content")
    if contents is not None:
        try:
            contents.export(referenced, beside)
        except FileExistsError as error:
            raise FileExistsError(error.errno, str(error), beside) from error
    try:
        driver = connection.connection.dbapi_connection
        assert isinstance(driver, sqlite3.Connection)
        return copy_database(driver, destination)
    except FileExistsError:
        if contents is not None:
            shutil.rmtree(beside)
        raise
    except BaseException:
        if contents is not None and not destination.exists():
            shutil.rmtree(beside)
        raise


def backup_live(engine: Engine, classes: tuple[type[LiveObject], ...], destination: Path, contents: ContentStore | None) -> Path:
    with engine.connect() as connection:
        # DB-API keeps the SELECT's read transaction open. The backup must use that
        # same view; an independent SQL writer can commit before export finishes.
        referenced = references_in_view(connection, classes) if contents is not None else set()
        return _copy_with_contents(connection, destination, contents, referenced)


def bring_to_head(engine: Engine, spec: StoreSpec) -> None:
    """比较库里记着的版本与迁移脚本的 head：空库升到最新，在 head 照常，其余拒绝开门。

    空库只走一条路：跑一遍整条迁移链，表只有迁移脚本一个来路，链上哪一步坏了在开发者自己的机器上就露出来。
    已有的库不自动迁移：迁移会改数据，迁不迁由人决定。没有版本记录却已经有表的库也是已有的库，不当空库升级。
    核对与升级在同一个事务里，升级中途失败整次回滚，
    库停在原处，不留下 batch 改表的 ``_alembic_tmp_`` 残表。

    :raises StoreOutOfDateError: 已有的库不在 head，写明是比代码旧还是比代码新。
    :raises StoreUnversionedError: 库里没有版本记录，却已经有表。
    :raises ValueError: 迁移目录里没有迁移脚本，或有不止一个 head。
    """

    with engine.begin() as connection:
        config = alembic_config(spec, connection)
        script = ScriptDirectory.from_config(config)
        heads = script.get_heads()
        if len(heads) != 1:
            raise ValueError(
                f"the migrations in {spec.migrations} have no revision yet; generate the first one" if not heads else f"the migrations in {spec.migrations} have {len(heads)} heads {sorted(heads)}; merge them into one"
            )
        [head] = heads
        current = MigrationContext.configure(connection).get_current_revision()
        if current is None:
            refuse_unversioned(connection, spec.path)
            command.upgrade(config, "head")
            return
        if current != head:
            known = {revision.revision for revision in script.walk_revisions()}
            raise StoreOutOfDateError(spec.path, current, head, newer=current not in known)
