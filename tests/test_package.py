"""包的公开名字：导入子模块不改变它们指的东西。"""

from __future__ import annotations

import subprocess
import sys

import pytest

# 子进程：包按需导入公开的名字，这条测试要看的是一个从未导入过子模块的解释器。
_SAME_APPLICATION_EVERY_TIME = """
import importlib
import kernel_wait

first = kernel_wait.daemon
second = kernel_wait.daemon
importlib.import_module(first.__module__)
third = kernel_wait.daemon
assert first is second is third, (first, second, third)
assert callable(first) and first.__name__ == "daemon", first
"""


@pytest.mark.integration
def test_the_hosted_application_is_the_same_function_however_often_it_is_read() -> None:
    """Python 导入子模块时把它设成父包的同名属性；模块与公开的应用同名时，第二次取到的是模块。"""

    subprocess.run([sys.executable, "-c", _SAME_APPLICATION_EVERY_TIME], check=True)
