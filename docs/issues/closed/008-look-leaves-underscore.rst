# 008 看一眼偶尔改掉了 _：子壳里那一眼的结果留在使用者的 _ 上

:发现: 2026-12-01，收桌前的门禁（kernel-wait 测试体系第 9 项）；主刀在带覆盖率、单核、三进程并发下 30 次复现 1 次
:代码版本: ``4d0a947``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 缺陷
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

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/008-look-leaves-underscore.rst``）

根因（确定性复现证实）：IPython 的 displayhook 是整个 shell 共用的一个对象，``run_cell_async`` 在执行用户代码之前把
``displayhook.exec_result`` 设成这一次的结果（IPython 9.19.1 ``interactiveshell.py:3512``），displayhook 往它里面填值
（``displayhook.py`` 的 ``fill_exec_result``）。前台一格报“在跑”时还在 ``run_cell`` 的准备阶段；一眼在子壳里先走过 3512，前台随后
把 ``exec_result`` 换成自己的，一眼的 42 就填进了前台的结果，一眼自己的 ``result.result`` 是 None，``underscore.py`` 据此判断“不是
这一眼的结果”而不换回。确定性复现：开机文件的 ``pre_run_cell`` 钩子把前台挡在准备阶段，一眼先走到它的代码再放前台，
一眼等前台走到它的代码才算出 ``x + 1``：修复前 ``_`` 是 42，修复后 41。

修法：``underscore.py`` 包住 ``shell.displayhook.update_user_ns``，在一把锁下设 ``_`` 并记下（序号, 线程）；一眼结束时只当最后
一次设 ``_`` 的正是这一眼（同一个序号与线程）才换回，换回也在这把锁下，前台不能在核对与换回之间插进来。不再看执行结果。
“前台恰好在一眼执行期间结束、设好的 ``_`` 不换掉”照旧成立（最后一次设它的是前台）。design.rst 约束表加一行，“看一眼”
那一段照新的做法写。

新增测试：``tests/test_look.py`` 的“一眼在前台走到代码之前开始，``_`` 仍换回”（集成，四扇门造出这个交错）；
``tests/test_underscore.py`` 的替身改成经 displayhook 设 ``_``，加“值填进前台结果、这一眼的 result 是 None 仍换回”与“一眼不显示
任何值时什么都不改”。拿掉修复时这两条新测试失败（``_`` 是 42；替身里 ``[42, 'previous', 'older']``）。

更正记录正文里的复现：正文写的“带 ``--cov`` 单核三进程并发 30 次失败 1 次”不能算作这个竞态的复现。那种跑法里几个 pytest 会话
共用项目目录下的覆盖率数据文件，开场的 erase 会删掉别的会话里 kernel 正在写的库，测试起的 kernel 里取覆盖数据的线程以
``no such table: context`` 抛出、打进格子的输出——这才是那时的失败（当时只看了最后一行，没有抓原文）。每个会话用自己的
``COVERAGE_FILE`` 以后，修复前与修复后的代码各 60 次全过：这个竞态单跑这一条几乎碰不上，只在门禁的全量负载里见过一次。
证明机制与修复的是上面的确定性复现与回归测试。
