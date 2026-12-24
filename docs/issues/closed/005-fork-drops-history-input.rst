# 005 !cmd 的格子从这一生的历史里缺席：IPython 在 fork 之前停掉历史线程，待写的输入行被丢下

:发现: 2026-12-01，伙伴小宁，kernel-wait 测试体系的背对背推导里只给一两个核压测时；主刀 2026-12-01 在新进程里复现
:代码版本: ``6d98b2e``
:性质: 缺陷
:影响: 最后一格是 !cmd 时，它在这一生的历史里缺席，kernel 随后退出就永久丢；门禁改并行以后机器忙时 test_life_history 会翻出来
:涉及: ``src/kernel_wait/history.py:109-130``、``tests/test_life_history.py``

## 现象与复现

一格是 ``!echo bang`` 这样经 fork 起子进程的格子时，它的输入行有时不在这一生的历史库里：``output_history`` 有它，``history``
（输入）没有，守护者的 ``history(n, n)`` 交回空列表；交下一格以后它才补写进去。下一格之前 kernel 退出（或被回收），这一行就
永远丢了；凭历史取回被后来的格子覆盖的那一格，也取不到它。

2026-12-01 伙伴小宁用 ``taskset`` 只给一两个核跑 ``-n 8`` 全量时，``tests/test_life_history.py::test_each_cell_keeps_the_same_output_as_the_kernel_object``
反复失败，现场正是第 6 格 ``!echo bang_5`` 的输入行缺席。确定性复现（让保存线程被唤醒以后晚 0.3 s 才往下走，模拟机器忙时它
还没轮到 CPU）：

.. code-block:: python

   # slowflag.py：作为 kernel 的开机文件
   import threading, time
   from IPython.core import history
   class Slow(threading.Event):
       def wait(self, timeout=None):
           r = super().wait(timeout); time.sleep(0.3); return r
   hm = get_ipython().history_manager
   if hm.save_thread is not None:
       hm.save_thread.save_flag.__class__ = Slow
   _init = history.HistorySavingThread.__init__
   def init(self, manager):
       _init(self, manager); self.save_flag = Slow()
   history.HistorySavingThread.__init__ = init

守护者以 ``startup=[slowflag.py]`` 领一台 kernel，交 ``print(get_ipython().history_manager.hist_file)`` 取库路径，等 1 s，交
``!echo bang``，等 3 s 再读库（主刀 2026-12-01 在新进程里复跑过，结果相同）：

.. code-block:: text

   不加 slowflag：history 输入行 [1, 2]，output_history 行 [1, 2]；history(2,2) 交回第 2 格
   加 slowflag：  history 输入行 [1]，   output_history 行 [1, 2]；history(2,2) 交回 []
                  再交一格 pass 以后输入行 [1, 2, 3]

## 原因

IPython 9.19.1 的 ``IPython/core/history.py``（实测与读码一致）：

* ``:1226-1227`` 在模块导入时 ``os.register_at_fork(before=HistoryManager._stop_thread)``：fork 之前停掉保存线程，免得它在 fork 那一刻
  握着锁；``_stop_thread``（``:858``）对每个实例调 ``_stop_save_thread``。
* 保存线程在 ``:1278`` 的 ``save_flag.wait()`` 醒来以后，``:1282`` 见到 ``_stop_now`` 就直接返回，不写缓存；``stop()``（``:1307``）的
  说明也写着它不先写出剩下的历史。
* ``!cmd`` 经 pexpect fork。``store_inputs`` 置了 ``save_flag``，保存线程还没轮到 CPU 时 fork 来了：停线程只置 ``_stop_now``，线程醒来
  直接返回，这一行留在缓存里，等下一格 ``store_inputs`` 重启线程才写出。

``%%bash`` 走 ``subprocess``（posix_spawn 或 fork）；会不会触发没有验（推断：subprocess 在 Linux 上多走 ``vfork``/``posix_spawn``，不调
at-fork 钩子）。上游有没有同样的报告没有搜。

## 修复要守住的

* 经 fork 起子进程的格子，它的输入行在这一格结束之前写进这一生的历史库：机器再忙（保存线程晚醒）也一样。
* 不改 IPython 在 fork 时停线程的做法本身（它防的是 fork 那一刻线程握着 sqlite 的锁）。
* 回归测试用确定的条件造出“保存线程晚醒”（像上面的 slowflag），不靠真实的机器负载。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/005-fork-drops-history-input.rst``）

kernel_wait.history 的扩展在 load_ipython_extension 里 ``os.register_at_fork(before=…)`` 登记一个钩子：缓存里还有没写下的输入时，
开一个短连接（选项照 IPython 的 ``connection_options``）调 ``writeout_cache`` 当场写进这一生的库。before 钩子按登记的逆序调用，
扩展比 IPython 晚登记，写出发生在 IPython 停保存线程之前；与保存线程的写同在 ``db_input_cache_lock`` 下，不会写两遍；
不用主线程的 ``history.db``，fork 可能发生在子壳或别的线程里。设计补在 design.rst 的约束表与“这一生的历史”。

新增 ``tests/test_life_history.py::test_a_cell_that_forks_is_in_the_history_when_it_finishes_even_if_the_saving_thread_is_late``：
开机文件让保存线程被唤醒后晚 0.3 s 才往下走，交 ``!echo`` 一格，格子一结束就读库，断言这一格的输入行在。拿掉修复时它失败
（库里只有第 1 格），修复后连跑 5 次都过。
