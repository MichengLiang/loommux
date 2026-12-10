"""A Python-first runtime for observable, controllable live objects.

A public Python class remains the source of truth. Hypermorph reflects its
state fields and methods, opens the instance in an ordered runtime, and
provides clients with its description, commands and committed state.
"""

# 名字表在旁边的 __init__.pyi：导入任何子模块之前 Python 先执行这个文件，所以这里只读那份目录，用到哪一件才导入哪一件
# （docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
