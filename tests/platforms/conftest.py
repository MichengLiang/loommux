"""平台这一家（``src/loommux/platforms``）：只认操作系统的那一层，现在是几种边界（scope、进程树）收得掉什么，守夜人等守护者退出、收掉这一生。

外部状态从 ``procfs`` 看。``macos/`` 是 macOS 译本自己的测试，只在那个平台上点名跑，带着自己的 ``pytest.ini``；这一份 ``conftest.py`` 那时不加载。
"""
