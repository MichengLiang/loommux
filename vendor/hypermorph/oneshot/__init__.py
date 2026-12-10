"""一次性的终端投影：命令树在开发时生成，每次调用对逐命令路由发一次请求（docs/explanation/one-shot-terminal.rst）。"""

import lazy_loader

__getattr__, __dir__, __all__ = lazy_loader.attach_stub(__name__, __file__)
