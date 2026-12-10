"""二进制的值：大的挪到行外（见 :ref:`二进制的值：大的挪到行外`）。

一张图片、一段音频是又一种公开值，寿命照字段上的声明说；它太大，住不进一行，所以字节按摘要住在内容仓里，
值是一个 :class:`Content` 引用。这个包只依赖核心：值与内容仓都不认识 HTTP。
"""

# 名字表在旁边的 __init__.pyi（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
