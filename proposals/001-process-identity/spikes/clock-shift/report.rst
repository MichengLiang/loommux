# 校时前后，同一棵进程树在守护者眼里还是不是原来那棵？

:做于: 2026-12-29，小圈
:代码版本: ``56fe5f9``
:对象: Linux / psutil 7.2.2 / loommux bb027d0

## 怎样重跑

在工作台的 Linux 环境从项目根运行下面的探针。外层用 ``unshare --user --map-root-user --pid --fork --kill-child --mount-proc`` 运行工作台 Python，设 8 秒超时（本次约 0.2 秒）。PID 1 是探针，进程靠管道关闭退出。探针不改系统时钟，只给这个解释器里的 psutil 换读数。每组先清枚举缓存，保留组内两轮间的缓存。

.. code-block:: python

   import os
   import time
   from unittest.mock import patch

   import psutil
   from loommux.platforms.process_tree import keeper

   assert os.getpid() == 1
   reader, writer = os.pipe()
   pid = os.fork()
   if not pid:
       os.setsid()
       os.close(writer)
       for escape in (False, True):
           if not os.fork():
               if escape:
                   os.setsid()
               os.read(reader, 1)
               os._exit(0)
       end = time.process_time() + 0.1
       while time.process_time() < end:
           pass
       os.read(reader, 1)
       os.wait()
       os.wait()
       os._exit(0)

   os.close(reader)
   root = psutil.Process(pid)
   try:
       while root.cpu_times().user + root.cpu_times().system < 0.08 or root.status() != 'sleeping':
           time.sleep(0.01)
       base = psutil._pslinux.boot_time()
       for muster in (False, True):
           for shift in (0, 5400, -5400):
               psutil.process_iter.cache_clear()
               tree = keeper.boundary_of(pid)
               if muster:
                   tree.muster()
               old = tree.usage()
               with patch.object(psutil._pslinux, 'boot_time', return_value=base + shift):
                   now = psutil.Process(pid)
                   group = {p for p in psutil.process_iter() if os.getpgid(p.pid) == pid}
                   group.update(now.children(recursive=True))
                   print(muster, shift, len(tree._members()), old[1], tree.usage(), now == root, now in {root: 1}, len(group))
   finally:
       os.close(writer)
       os.waitpid(pid, 0)

## 结果

根 2 带同组 3 和另起会话的 4。以下是旧实现，CPU 的绝对值随机器变化。候选算法每次都认出三个成员；新取的根与旧根相等，用它查旧根作键的字典也都命中。

.. code-block:: text

   点名    偏移（秒）    旧实现认出的号    累计 CPU（毫秒）
   否           0       2 3 4            90 → 90
   否       +5400       2 3              90 → 180
   否       -5400       无               90 → 无读数
   是           0       2 3 4            90 → 90
   是       +5400       2 3 4            90 → 180
   是       -5400       2 3 4            90 → 90

## 说明不了什么

实验只读成员与用量，未执行回收。候选算法只验证了根仍活着时的组与树的并集、相等与字典查找。根先退出、重发 PID、跨平台与真正的休眠要分别验证；不能把 90 毫秒写成测试期望。
