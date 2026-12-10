"""明确启动值、约定目录、认领与活名片：默认账户级、按需存在的本机服务。

完整启动快照在 :mod:`hypermorph.daemon.config`，约定的地方、认领与名片在 :mod:`hypermorph.daemon.convention`，拉起与找到或拉起在
:mod:`hypermorph.daemon.spawning`，当一座楼跑在 :mod:`hypermorph.daemon.serve`；``python -m hypermorph.daemon`` 是
拉起时运行的入口。推导见 :ref:`有人用时才在的楼：木棉琴房与用户级守护进程的设计` 的“找到楼”，分层见 :ref:`代码放在哪一层`。

``serve_daemon`` 要服务端的依赖（``server`` 或 ``http`` extra），只在取用时导入：只找楼、连楼的客户端不必装它。
"""

# 名字表在旁边的 __init__.pyi（docs/explanation/infrastructure.rst 的“导入：包根是目录”）。
import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
