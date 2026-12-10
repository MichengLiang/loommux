"""持久化：照字段上的生命周期声明，把值写进 SQLite、恢复回来。

设计在 :ref:`持久化：值的生命周期`：开发者只说生命周期（``Kept``、``Resident``、``@cold``），表是留存字段的投影，
存储对象照着去写、去恢复。公开的入口见参考页 :ref:`持久化`，落地的样子见 :ref:`persistence-spec`。

原语彼此不认识：表的投影在 :mod:`hypermorph.store.projection`，一行与状态的互转在
:mod:`hypermorph.store.rows`，引擎、事务访问与在线备份在 :mod:`hypermorph.store.engine`。组合把它们按最常见的走法
接好：一份存储的说明在 :mod:`hypermorph.store.spec`，开库、版本核对与服务没开时的备份在 :mod:`hypermorph.store.database`，
Alembic 的接法在 :mod:`hypermorph.store.alembic`，存储对象与 ``open_store`` 在 :mod:`hypermorph.store.store`。

这个包要 ``store`` extra（SQLAlchemy 与 Alembic）；核心不导入它，不装这一组时别的旅程照常可用。
"""

# 名字表在旁边的 __init__.pyi（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
