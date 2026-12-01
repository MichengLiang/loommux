# 008 看一眼偶尔改掉了 _：子壳里那一眼的结果留在使用者的 _ 上

:发现: 2026-12-01，收桌前的门禁（kernel-wait 测试体系第 9 项）；主刀在带覆盖率、单核、三进程并发下 30 次复现 1 次
:代码版本: ``8c59d8d``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:影响: IPython 里的人或 Agent 看一眼以后，_ 可能变成那一眼的结果，下一格以为是上一格的
:涉及: ``src/kernel_wait/underscore.py``、``tests/test_look.py:14-34``

## 现象与复现

``tests/test_look.py::test_a_look_answers_while_the_foreground_holds_the_main_thread_and_leaves_no_trace``：前台一格占着主线程（停在闸门上），
子壳里看一眼 ``x + 1``（交回 42），放开前台以后交一格 ``print([...], repr(_))``，期望 ``_`` 仍是上一格的 41，偶尔是 42：

.. code-block:: text

   AssertionError: In [3] · 4 ms:
     ['x = 41\nx', "import os as _os, time as _time\nwhile not ...gate-foreground'):\n    _time.sleep(0.01)"] 42

2026-12-01 的门禁里出现一次（8 个 worker、带覆盖率；完整输出曾在 ``tmp/gate/20261201-145618.txt``）。主刀随后复现：

* 不带覆盖率，``taskset -c 0`` 下 3 个进程并发、各把这一条连跑 10 次：30 次全过。
* 同样的条件加 ``--cov``（测试起的 kernel 里多了每 0.1 s 取一次覆盖数据的线程，coverage 也在 kernel 里跟踪执行）：30 次失败 1 次。

## 原因

还没找到。已知（读 ``src/kernel_wait/underscore.py``）：看一眼是 ``store_history=False`` 的执行，displayhook 照样设 ``_``；扩展在
``pre_run_cell`` 按线程记下 ``_``、``__``、``___``，在 ``post_run_cell`` 只当 ``_`` 正是这次执行的结果（``result.result``）时换回去。
42 是小整数，``is`` 比较本身成立；所以换回没有发生，多半是 ``result.result`` 不是 42（例如为 None），或前后两个钩子不在同一个线程上
触发、按线程记的那一份对不上。推断：IPython 的 displayhook 是整个 shell 共用的一个对象（``displayhook.exec_result`` 在 ``run_cell`` 开头
被设成这一次的结果对象），前台与子壳两个线程同时执行时，这一处可能交错。没有验证。

## 修复要守住的

* 不进历史的执行（看一眼）结束以后，``_``、``__``、``___`` 是它开始之前的样子，不论前台那一格同时在做什么。
* 前台那一格恰好在一眼执行期间结束、设好的 ``_`` 不能被换掉（``underscore.py`` 模块说明里的那条）。
* 回归测试用确定的条件造出那个交错，不靠覆盖率或负载碰运气。
