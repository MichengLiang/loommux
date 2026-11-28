# kernel 里：监视与环境的话

## 监视

kernel 的命名空间里有 ``watches``：

.. code-block:: python

   watches.start("pipeline", pipeline.run())
   watches.start("ready", pipeline.ready.wait())
   watches.start("test", run_tests(), full_output=True);
   watches["ready"].cancel()
   watches                                      # 各监视的名字与状态

登记的那一行若是格子的最后一行，末尾写分号：``watches.start`` 交回 ``Watch``，IPython 照常把它显示成这一格的输出，而监视的
状态在等它的那一页上另有一段。

监视作为 kernel 事件循环上的任务运行：格子登记完它就结束，等它的一方在 kernel 之外等（``cell`` 的 ``watches``、格子头的
``--watch``，或 ``wait``）。它打印的、展示的与不为 None 的返回值进它自己的输出，与格子的分开。长时间的同步工作放进线程或
子进程：同步阻塞会占住事件循环，所有监视随之停住。

## 环境的话

开机文件装进 kernel 的环境（体征这样的工具）对使用者说话：

.. code-block:: python

   from kernel_wait import notify, speaker

   notify("⚠ 可用内存跌破 2G")
   say = speaker("训练进度", budget=50_000)
   say("epoch 3/10 …")

说的话进 kernel 对象的 ``notices``，醒来那一页装在 ``<notice>`` 信封里，不混进格子的输出。一个说话者在一格里默认至多说 8,192
token，要说长话就先用 ``speaker`` 登记上界；越过上界时，它在这一格说的话换成一份报告，像 traceback 一样列出说话与登记的地方。
环境的代码也可以不导入 kernel-wait，照 workbench 的 notice 约定发一条展示消息（MIME 类型 ``application/vnd.workbench.notice``），
体征就是这样发的。
