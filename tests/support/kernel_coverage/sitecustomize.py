"""测试起的 kernel 趁活着把覆盖数据写下：守护者停 kernel 时它最后收到的是 SIGKILL，退出时来不及写。

只在门禁量覆盖率时由 tests/conftest.py 放上 PYTHONPATH（docs/explanation/testing.rst 的“覆盖率”）：coverage 的
``patch = ["subprocess"]`` 让子进程经 site-packages 的 ``a1_coverage.pth`` 开始量，site 先处理 .pth、再导入本模块，所以这里
已经拿得到那一份 Coverage。
"""

import sys
import threading
import time

import coverage

# 每隔这么久把采集器手上的数据写进数据库。SIGKILL 前最后这一段会丢，所以门槛留了余量。
_FLUSH_SECONDS = 0.1


def _flush(measuring: coverage.Coverage) -> None:
    while True:
        time.sleep(_FLUSH_SECONDS)
        # get_data() 只把采集器手上的冲进数据库；不调 save()：coverage 7.16 第一次写数据文件时把当时内容的哈希钉进文件名，
        # 合并按它去重，之后写进去的会被当成重复悄悄丢掉。
        measuring.get_data()


# 只认 .pth 启动的那一份，只在 kernel 里：pytest 的 worker、守护进程、命令行都正常退出、自己写下数据；worker 里还有
# pytest-cov 自己的那一份，别的线程去碰它会出错。
_measuring = getattr(coverage.process_startup, "coverage", None)
if _measuring is not None and "ipykernel_launcher" in sys.orig_argv:
    threading.Thread(target=_flush, args=(_measuring,), name="kernel-wait test coverage", daemon=True).start()
