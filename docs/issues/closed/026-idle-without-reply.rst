# 026 kernel 发了 idle 却没发 execute_reply 的一格永远在跑

:发现: 2026-12-09，小汤，审读 loommux#025 的背对背推导时照伙伴的发现复现
:代码版本: ``016d666``
:性质: 缺陷
:影响: 中断落在 ipykernel 执行正文之前或之后的那一小段时，kernel 永远显示在跑、拒收后来的格子，只能重启；正文之后那一段恰是格子快结束、看门狗或人按下中断的时刻
:涉及: ``src/loommux/contract/translator.py:96-110``

## 现象与复现

ipykernel 在调 IPython 之前先在 ``do_execute`` 里做一次输入转换（``shell.transform_cell``）；中断落在这一段时，这一格再也不结束。
自然的窗口只有约 0.2 毫秒，复现时把它拖长：

.. code-block:: python

   probe = await Kernels.create("probe", parent=Kernels.name)
   await loommux.wait(probe)
   await loommux.cell(probe, """
   import functools, threading, time
   ip = get_ipython()
   original = ip.transform_cell
   @functools.wraps(original)
   def slow(*args, **kwargs):
       if threading.current_thread() is threading.main_thread():
           time.sleep(0.8)
       return original(*args, **kwargs)
   ip.transform_cell = slow
   """)
   await probe.submit("print('body ran')")
   await probe.interrupt()

.. code-block:: text

   8 秒后：wait 以 quiet 醒来，输出为空；snapshot 的 status 是 busy，cell 是 cell-2 · running
   23 秒后：仍是 busy / running；submit("1") → CommandUnavailableError: 正在执行 cell-2，等它结束再交

正文之后也有这样一段：正文跑完以后，ipykernel 还要组装回执（``do_execute`` 的收尾、``execute_request`` 里的 ``finish_metadata`` 与
``session.send``）。把 ``finish_metadata`` 拖慢 0.8 秒，交 ``print('body ran')``，0.3 秒后中断：

.. code-block:: text

   8 秒后：wait 以 quiet 醒来，输出是 body ran；status 仍是 busy，cell 仍是 running

只能重启或回收。2026-12-09 小棉在背对背推导 loommux#025 时先撞上（同一种拖慢法，压测 370 次自然撞上 0 次），小汤照上面复现。

## 原因

两段都一样：ipykernel 7.4 的 ``Kernel.dispatch_shell`` 调处理函数时 ``except KeyboardInterrupt``：记一行 ``KeyboardInterrupt caught in kernel.``，
然后照常发出 idle；``execute_request`` 在那之前就被打断了，``execute_reply`` 没有发出（读源码）。loommux 的读者在 idle 与
``execute_reply`` 两条收尾消息都到了才收尾（``src/loommux/contract/translator.py:96-110`` 的 ``_closing``），所以这一格停在 running，
守卫照它拒收后来的格子。

loommux 0.4 遇到过同一件事并修过（CHANGELOG 0.4.0 的 Fixed，loommux 0.4 的 #002 后一半：“A cell interrupted before its code ran,
which ipykernel ends without an execute_reply, is reported interrupted”；它在 idle 以后最多再等回执 2 秒，workbench 的
``projects/loommux-archive/src/loommux/kernel/session.py:24-28``）。重写以后这一条没有带过来。

## 修复要守住的

* kernel 已经发了 idle、这一格的 ``execute_reply`` 不会再来时，这一格结束，结局说得出它没有执行完（被中断），守卫随之放行下一格。
* 回执照常会来的格子（回执晚于 idle 到达是常态，两条消息走不同的通道）照旧以回执的状态结束，不被提前收尾。
* 历史、``Outputs`` 与醒来那一页对这一格的说法彼此一致。

## 采纳

:采纳: 2026-12-09，小汤

要做：设计写在 docs/explanation/foreground.rst 的“回执一定发出”（约束四行、边界一条、考虑过五条、借了谁一行）。主刀与小宁（2026-12-09）的背对背推导形状一致：补在 kernel 里，包住 ipykernel 的执行请求处理函数，回执没发就补，守护者不计时。对照以后补进来的：中断落在 IPython 推进格子号之前时把号占上（不占时下一格同号、两格输出在历史里混在一起，实测）；补的那一段把 SIGINT 设为忽略（实测否则重新卡死）；冲出处理函数的异常一并补（实测 finish_metadata 抛出时同样卡死，根因相同）。“修复要守住的”第一条里“结局说得出它没有执行完”只对正文之前那一段成立：正文之后那一段代码已经跑完，回执的话照实说。上游 https://github.com/ipython/ipykernel/issues/845 是同一类症状，订阅它。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/026-idle-without-reply.rst``）

kernel 里新加扩展 ``loommux.in_kernel.reply``（``--ext`` 登记在 ``keeper/process.py``，紧跟 ``interrupt``）：包住 ``kernel.session.send`` 记下哪些请求发了 ``execute_input``、哪些有了 ``execute_reply``，把执行请求的处理函数换成一层包装。冲出 ``KeyboardInterrupt`` 或 ``Exception``、回执还没发时补一份：主线程先忽略 SIGINT；中断落在 IPython 推进格子号之前时把号占上、原文存进历史；经 ``showtraceback`` 发出错误，再发 ``status`` 为 ``error`` 的回执；写 ``cell.reply_supplied``。回执已经发出以后冲出来的原样交还 ``dispatch_shell``。设计写进 ``docs/explanation/foreground.rst`` 的“回执一定发出”，规格写进 ``docs/reference/spec.rst`` 的“kernel 里”与“kernel 进程”，事件写进 ``contract/logs.py`` 的目录与 ``docs/explanation/logs.rst``；上游 https://github.com/ipython/ipykernel/issues/845 进了工作台的订阅。新增 ``tests/test_reply.py`` 一条（真守护者与 kernel，开机文件在 ``transform_cell`` 与 ``finish_metadata`` 里等门，确定性）：正文之前被中断的一格以那句 ``KeyboardInterrupt`` 结束、正文没执行、它是 ``In[n]``、原文进了历史、下一格是 ``In[n+1]`` 且 ``Outputs[n]`` 不含下一格的输出；正文之后被中断的一格输出照在、以另一句结束；``finish_metadata`` 抛出时以那个异常结束；之后照常接下一格；日志里三条 ``cell.reply_supplied``。撤掉 ``--ext`` 时这条失败（第一格停在 running）。
