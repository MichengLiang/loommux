"""IPython 长期宿主及其 Python 对象投影。"""

# 名字表在旁边的 __init__.pyi（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
