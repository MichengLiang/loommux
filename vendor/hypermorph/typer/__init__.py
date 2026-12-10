"""把已知对象描述离线投影成 Typer 命令组；连接与实例选择由应用拥有。

本模块的可选依赖只在显式导入时加载，核心不导入终端框架。
准确合同见 :ref:`Typer 命令行投影`，推导见 :ref:`从对象描述到终端命令`。
"""

# 名字表在旁边的 __init__.pyi（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
