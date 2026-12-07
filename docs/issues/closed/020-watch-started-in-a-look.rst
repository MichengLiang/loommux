# 020 在看一眼里登记监视，这台 kernel 之后的监视都不跑了

:发现: 2026-12-03，小汤，shellwork 与 kernel-wait 联动那一轮实测看一眼时
:代码版本: ``c09e11e``
:影响: 在看一眼里登记过一次监视以后，这台 kernel 上再登记的监视都不跑，等它的人只能等到闹钟
:涉及: ``src/kernel_wait/in_kernel/watches.py:54、145-149``、``docs/explanation/watches.rst:66-67``

## 现象与复现

一台新开的 kernel，先在看一眼里登记一个监视，再从主壳登记一个：

.. code-block:: text

   看一眼：watches.start("在一眼里登记", 小活())
           → <Watch '在一眼里登记' running>，不报错
   一格：  watches.start("主壳登记", 主壳的活()); await anyio.sleep(1); watches
           → Watches(在一眼里登记=ok, 主壳登记=running)

``小活`` 打印一行、睡 0.3 秒；``主壳的活`` 只打印一行。一眼里登记的那个跑完了；主壳登记的那个一直是 running，
那一行也没有打出来。之后在这台 kernel 上登记的监视都是这样。在 ``c09e11e`` 上用一台一次性的子 kernel 实测（2026-12-03）。

## 原因

``Watch`` 记下登记它的线程上正在跑的事件循环（``watches.py:54``）。登记处第一次登记时，在那个循环上挂根任务，
之后的监视都由根任务的任务组来跑（``watches.py:145-149``）。看一眼在子壳的线程里执行，那里有子壳自己的循环：第一次登记
发生在看一眼里，根任务就挂到了子壳的循环上，``watches._root.get_loop()`` 不是主线程的循环（实测）。之后主壳登记的监视
经内存流交给那个根任务，子壳的循环不再为它转，监视就停在 running。

设计里写着“不在看一眼里调 ``start``”（``docs/explanation/watches.rst:66-67``），代码没有挡住。

## 修复要守住的

* 不在主壳线程上调 ``watches.start``，当场报错，说清要到主壳的格子里登记；不登记、不挂根任务。
* 被拒以后，主壳登记的监视照常跑。
* 看一眼里 ``cancel()`` 监视照旧生效（kernel-wait#010）。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/020-watch-started-in-a-look.rst``）

``Watches.start`` 开头先看线程：不在主线程上（看一眼在子壳的线程里）就关掉交来的协程、抛 ``RuntimeError``，说清要到主壳的格子里登记，不登记、不挂根任务。``start`` 的 docstring 补上 ``:raises RuntimeError:`` 与原来就会抛、没写出来的 ``:raises ValueError:``；``docs/explanation/watches.rst`` 的“边界”写明看一眼里调 ``start`` 当场报错与为什么。新增 ``tests/test_watches.py::test_a_watch_started_from_a_look_is_refused_and_the_main_shells_watches_still_run``：看一眼里登记交回 ``RuntimeError``，之后主壳登记的监视照常跑完、输出在，看一眼那个名字不在状态里。修复之前它在第一条断言上失败（一眼的输出为空）。看一眼里取消监视的那条（kernel-wait#010）照常通过。
