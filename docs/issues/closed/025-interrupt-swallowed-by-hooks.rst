# 025 中断落在开头的钩子里被 IPython 吞掉：格子照常跑完

:发现: 2026-12-09，小汤，对照 loommux 0.4 的策略表复测中断时
:代码版本: ``9963a0e``
:性质: 缺陷
:影响: 交了一格马上中断（程序里的 submit 加 interrupt、看门狗、伙伴）时，中断落空，格子照常跑完
:涉及: ``docs/explanation/foreground.rst:36-37``、``src/loommux/in_kernel/wakeup.py``

## 现象与复现

在 kernel 里开一台子 kernel（开机文件照 workbench 的 ``.loommux/startup/``，装着体征），交一格同步长睡，交完立刻中断：

.. code-block:: python

   probe = await Kernels.create("probe", parent=Kernels.name)
   await loommux.wait(probe)
   for i in range(6):
       await probe.submit("import time; time.sleep(5); print('ran to end')")
       await probe.interrupt()
       w = await loommux.wait(probe, timeout=9, silence=9)

六次里六次：``interrupt`` 没有被拒，格子睡满 5 秒，打出 ``ran to end``。输出开头是一段

.. code-block:: text

   Error in callback <bound method Vitals._before_cell of …> (for pre_run_cell), with arguments …
   …
   KeyboardInterrupt                         Traceback (most recent call last)
   File ~/workbench/.aktant/vitals_ipython/api.py:265, in Vitals._before_cell(self, info)
   --> 265     self._before_scan = _impl.scan()
   …

交完等 1 秒再中断，三次都在 1 秒处停下。

## 原因

ipykernel 7.4 在调用消息的处理函数之前换上 ``default_int_handler``（``kernelbase.py`` 的 ``pre_handler_hook``），
``execute_request`` 随后发出 ``execute_input``，再进 ``shell.run_cell``；IPython 9.19.1 的 ``run_cell_async`` 在编译与执行正文
之前依次触发 ``pre_execute`` 与 ``pre_run_cell``。``EventManager.trigger`` 对每个回调 ``except (Exception, KeyboardInterrupt)``：
打印、``showtraceback()``，接着跑下一个回调，再接着执行正文（``IPython/core/events.py``，读源码）。所以 SIGINT 落在这些
回调里时，打断的是回调，格子照常跑完。

窗口的宽度就是开头那几个回调的耗时：体征的 ``_before_cell`` 要扫一遍 ``/proc``，几十毫秒。:ref:`忙时拒收` 里 ``interrupt``
的守卫要求读者已经看到 ``execute_input``，这时中断处理已经换上，守卫放行，中断照样落空（实测：守卫四次都放行，两次落空）。

这不是 loommux 0.4 修过的那一种（CHANGELOG 0.4.0，loommux 0.4 的 #002：请求的处理函数开始之前 SIGINT 是忽略）：那一种
由守卫挡住了，这里是守卫之后、正文之前的另一段。在 https://github.com/ipython/ipython 里没有搜到报过的（2026-12-09）。

## 修复要守住的

* 已经开始执行的格子，中断落在 ``pre_execute`` 或 ``pre_run_cell`` 的回调期间：这一格以 ``KeyboardInterrupt`` 结束，正文
  不执行，同步与异步的格子都一样；``execute_reply`` 照常发出，原文照常进历史。
* 正在执行正文的格子照常中断；异步格子 0.2 秒内停下（唤醒描述符）照旧。
* 一格在执行之前就失败（语法错误）以后，下一格的中断照常。
* 看一眼（子壳的线程）不受影响；``_`` 与表达式的值不受影响。

## 采纳

:采纳: 2026-12-09，小汤

要做：设计写在 docs/explanation/foreground.rst 的“落在开头钩子里的中断”，约束表四行、边界两条、考虑过四条。背对背推导（小棉，2026-12-09）以后改了两处：一、“修复要守住的”第一条里“同步与异步的格子都一样”不成立：异步格子执行时 ipykernel 换上的处理函数只排一次取消，回调里没有被吞的中断，照现有的取消（实测 0.05 秒以 CancelledError 结束），只要求同步的格子以 KeyboardInterrupt 结束、正文不执行；二、形状取“接住回调里的中断、正文之前由 AST 变换兑现”，不取“回调期间把中断换成只记一笔”：慢的钩子会拖住中断（实测钩子睡 6 秒时 6.04 秒对 0.27 秒）。ipykernel 的 transform_cell 那一段的窗口另开 loommux#026。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/025-interrupt-swallowed-by-hooks.rst``）

kernel 里新加扩展 ``loommux.in_kernel.interrupt``（``--ext`` 登记在 ``keeper/process.py``，紧跟 ``figures``）：包住实例上已有的 ``events.trigger``，主线程上的 ``pre_execute``、``pre_run_cell`` 由它依次调回调，回调里的 ``KeyboardInterrupt`` 不打印、记一笔，``pre_execute`` 开头清掉；``shell.ast_transformers`` 末尾的一道变换看到这一笔，把正文换成 ``raise KeyboardInterrupt("中断落在正文执行之前，这一格的代码一行也没有执行")``。异步格子照 ipykernel 的取消，不经手（采纳一节）。设计写进 ``docs/explanation/foreground.rst`` 的“落在开头钩子里的中断”，规格写进 ``docs/reference/spec.rst`` 的“kernel 里”与“kernel 进程”。``tests/test_interrupt.py`` 新增一条（真守护者与 kernel，开机文件里的钩子等门，确定性）：语法错误的格子在钩子里挨了中断，下一格照常执行；普通格子在钩子里挨了中断，以这句 ``KeyboardInterrupt`` 结束，正文没有执行，原文进了历史；停着期间看一眼照常回答。撤掉 ``--ext`` 时这条失败（那一格以 ok 结束）。ipykernel 的 ``transform_cell`` 那一段另记 loommux#026。
