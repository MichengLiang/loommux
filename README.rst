===========
kernel-wait
===========

格子只启动，等待在别处。

kernel-wait 是一个守护者：一个 Python 对象，按名字拉起与收掉 IPython kernel，把每个 kernel 发出的消息归成"此刻"的
样子，摆几个立即返回的按钮。格子在 kernel 里登记它关心的事（监视），登记完就结束；想等的一方在 kernel 之外观察，
自己定唤醒条件与闹钟，放弃等待就是走开。

守护者建在 Hypermorph 上：在 IPython 里交给 Workbench 托管，它跨格子存活；交给 ``RuntimeServer``\ ，它就是守护进程。
本地与远程的句柄写法相同，同一个地址还有一张检查器网页。


手感
====

.. code-block:: python

   from hypermorph import Workbench
   import kernel_wait

   bench = await Workbench.start()
   await bench.enter(kernel_wait.daemon)               # 守护者开张
   door = await bench.serve(port=8811)                 # 需要时开门：浏览器打开就是检查器

   daemon = await bench.client.get("daemon")
   await daemon.create("build", cwd="/home/t103o/workbench/projects/x")
   build = await bench.client.get("build")             # 名字就是身份

   await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)
   woke = await kernel_wait.cell(build, "watches.start('test', run_tests())")   # 提交，再等这一格；最多 10 秒
   woke = await kernel_wait.wait(build, kernel_wait.watch_finished("test"), timeout=900, silence=120)
   woke.reason, woke.output

   board = await bench.client.get("board")             # 看板：各 kernel 占多少资源，守护者每 2 秒问一遍
   (await board.snapshot()).to_dict()

另一个 Python 程序用 ``await Workbench.connect("http://127.0.0.1:8811")`` 连进来，取得同样的句柄。


跑起来
======

.. code-block:: sh

   just story   # 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
   just check   # ruff format、ruff check、basedpyright、pytest、reST 语法
   just serve   # 守护进程：http://127.0.0.1:8811/ 是检查器

项目自带环境（``.venv``\ ，Python 3.13.16），不属于 workbench 的 uv 工作区；Hypermorph 以可编辑的路径依赖引入
（\ ``../../playground/Hypermorph``\ ）。只在 Linux（WSL2）上跑过。


文件
====

.. code-block:: text

   docs/design.rst            为什么是这个形状
   docs/spec.rst              规格：对象、命令、消息、等待
   src/kernel_wait/
       application.py         守护者：托管它的应用 daemon()、daemon 对象、每个 kernel 的监督
       kernel.py              kernel 对象：此刻的状态、命令与守卫
       board.py               看板：各 kernel 此刻占多少资源
       events.py              读者交给 kernel 对象的事件
       reader.py              读者：把 Jupyter 消息译成事件
       process.py             一个 kernel 进程：启动、执行、中断、重启、停下、等它退出、问它占多少资源
       watches.py             kernel 里的监视登记处（IPython 扩展）
       sideband.py            旁路消息：kernel 对守护者说的控制话与 notify
       waiting.py             观察者的等：wait、cell 与唤醒条件
       __main__.py            守护进程入口
   story/journey.py           旅程
   story/environment.ipy      旅程用的环境：开机文件，格子跑久了就经旁路说一句
   tests/                     读者的翻译、kernel 对象的守卫与状态、看板、等待的四种醒法
