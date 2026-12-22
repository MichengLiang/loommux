"""测试起的 kernel 趁活着把覆盖数据写下：kernel 不一定走得到退出那一步，自己崩溃的、道别的期限到了被 SIGKILL 的，来不及写。

只在门禁量覆盖率时由 tests/conftest.py 放上 PYTHONPATH（:ref:`覆盖率`）：coverage 的
``patch = ["subprocess"]`` 让子进程经 site-packages 的 ``a1_coverage.pth`` 开始量，site 先处理 .pth、再导入本模块，所以这里
已经拿得到那一份 Coverage。
"""

import os
import sys
import threading
import time
from pathlib import Path

import coverage

# 每隔这么久把采集器手上的数据写进数据库。SIGKILL 前最后这一段会丢，所以门槛留了余量。
_FLUSH_SECONDS = 0.1


def _flush(measuring: coverage.Coverage) -> None:
    while True:
        time.sleep(_FLUSH_SECONDS)
        # get_data() 只把采集器手上的冲进数据库；不调 save()：coverage 7.16 第一次写数据文件时把当时内容的哈希钉进文件名，
        # 合并按它去重，之后写进去的会被当成重复悄悄丢掉。
        measuring.get_data()


def _launcher() -> Path | None:
    """这个进程是守护者拉起的 kernel 时，它的入口（``in_kernel/launch.py``）；它从守护者留下的那一份代码起，不从 ``src/loommux``。"""

    for argument in sys.orig_argv:
        if argument.endswith("/loommux/in_kernel/launch.py"):
            return Path(argument)
    return None


def _of_the_copy(package: Path, instead_of: coverage.Coverage) -> coverage.Coverage:
    """换成只量那一份的：量哪里在开始之前就定下，.pth 启动的那一份改不了。合并时照 ``[tool.coverage.paths]`` 归回 ``src/loommux``。"""

    instead_of.stop()
    measuring = coverage.Coverage(config_file=f":data:{os.environ['COVERAGE_PROCESS_CONFIG']}")
    measuring.set_option("run:source", [str(package)])
    measuring.start()
    return measuring


# 只认 .pth 启动的那一份，只在 kernel 里：pytest 的 worker、守护进程、命令行都正常退出、自己写下数据；worker 里还有
# pytest-cov 自己的那一份，别的线程去碰它会出错。测试自己以 ipykernel_launcher 起的 kernel 读的是 src/loommux，照原样量。
_measuring = getattr(coverage.process_startup, "coverage", None)
_entry = _launcher()
if _measuring is not None and (_entry is not None or "ipykernel_launcher" in sys.orig_argv):
    if _entry is not None:
        _measuring = _of_the_copy(_entry.parents[1], _measuring)
    threading.Thread(target=_flush, args=(_measuring,), name="loommux test coverage", daemon=True).start()
