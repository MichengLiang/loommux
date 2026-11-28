# kernel 里：监视、环境的话与别的 kernel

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

## 管别的 kernel：Kernels

kernel 的命名空间里有 ``Kernels``，连回托管这个 kernel 的守护者。用的还是那一套句柄与 ``kernel_wait.cell``、``look``、``wait``：

.. code-block:: python

   import kernel_wait

   build = await Kernels.create("build")                   # 工作目录省略时取这个 kernel 此刻的
   await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)
   woke = await kernel_wait.cell(build, "import pytest; pytest.main(['-q'])")
   board = await Kernels.get("board")
   Kernels.name                                            # 这个 kernel 自己的名字

在一格里等另一个 kernel，这个 kernel 的主壳就在这一格里忙着。要它空着，把等待登记成监视，再在外面等这个监视：

.. code-block:: python

   watches.start("build", kernel_wait.cell(build, "import pytest; pytest.main(['-q'])", timeout=900, silence=120));

``build`` 醒来那一页就是这个监视的输出；交这一格时写 ``%%kernel_wait --watch build``，醒来就看得到它。中断等待的那一格只是
不等了，``build`` 照常跑；要停下它，``await build.interrupt()``。

领来的 kernel 是守护者的孩子，与在别处领的一样：名字是全局的，撞了是 ``NameTakenError``；它不随领它的 kernel 回收，用完
``await build.recycle()``。``Kernels`` 要守护者交出了地址：``kernel-wait serve`` 总会交，IPython 里托管时见“托管守护者，
领 kernel”。
