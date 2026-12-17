"""平台这一家（``src/loommux/platforms``）：几种边界收得掉什么，守夜人在守护者退出时收掉这一生。

只认操作系统的那一层；边界现在有 scope 与进程树两种。
外部状态从 ``procfs`` 看。``macos/`` 是 macOS 译本自己的测试，只在那个平台上点名跑，带着自己的 ``pytest.ini``；这一份 ``conftest.py`` 那时不加载。
"""
