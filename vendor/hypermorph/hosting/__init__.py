"""托管：会吐流的东西交给一位管家（:ref:`托管：会吐流的东西交给一位管家`）。

一个公共组合（:ref:`代码放在哪一层`）：托管的那一半——全知的管家对象 :class:`Hosting`、三种报告、业务的形状 :class:`Business`、
手 :class:`Hands`、开门 :func:`host` 与它的监督、档案 :func:`open_archive`、合同检查 :mod:`hypermorph.hosting.contract`——写在
这里；对面是什么、手里拿什么资源、有哪几条布置命令，由应用写。

这个包要 ``hosting`` extra（档案建在 :mod:`hypermorph.store` 上，带着 SQLAlchemy 与 Alembic）：持久化是托管的一部分。
``import hypermorph`` 不加载它。
"""

# 名字表在旁边的 __init__.pyi（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
