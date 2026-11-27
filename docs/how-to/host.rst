# 托管守护者，领 kernel

守护者是一个宿主持有的应用。在 IPython 里交给 Hypermorph 的 Workbench 托管：它住在 Workbench 自己的线程里，跨格子活着，托管它的
kernel 跑一个阻塞的格子，它照常读消息、照常回答。kernel-wait 是 workbench 工作区的成员，任何一个 workbench kernel 里都能直接托管。

.. code-block:: python

   from hypermorph import Workbench
   import kernel_wait

   bench = await Workbench.start()
   await bench.enter(kernel_wait.daemon)
   door = await bench.serve(port=8811)        # 需要时开门：同一个地址的 / 是检查器网页

每个 kernel 开机与重启时都要执行的文件（例如体征），用 ``functools.partial`` 绑给 ``daemon`` 的 ``startup``：

.. code-block:: python

   from functools import partial

   await bench.enter(partial(kernel_wait.daemon, startup=["/home/t103o/workbench/.aktant/vitals_ipython/api.py"]))

## 领一个 kernel

.. code-block:: python

   daemon = await bench.client.get("daemon")
   await daemon.create("build", cwd="/home/t103o/workbench/projects/x")
   build = await bench.client.get("build")     # 名字就是身份
   await kernel_wait.wait(build, kernel_wait.is_idle, timeout=30)

``create`` 立即返回，kernel 这时在启动中；等到空闲再交格子。进程起不来时 kernel 变成“没能启动”，原因在它的 ``error`` 里。

## 重启、回收与收摊

``await build.restart()`` 重启：变量与监视随旧进程消失，这一生派生的进程一起收掉，这一生的历史随之删掉。``await build.recycle()``
回收：进程停下，对象离开目录，等它的人以 ``ended`` 醒来。``await bench.aclose()`` 关掉守护者，收掉它拉起的全部 kernel。
守护者来不及收尾就消失时（被强杀，或宿主不经 ``aclose`` 退出），每一生自己收掉自己。

## 隔着网络用同一个守护者

守护进程是 ``kernel-wait`` 命令（或 ``python -m kernel_wait``），默认听 ``127.0.0.1:8811``：``--port 0`` 由系统挑端口，
``--announce`` 在开始听以后往标准输出报一行实际地址，``--startup FILE`` 给开机文件。另一个 Python 程序连进来，句柄的写法相同：

.. code-block:: python

   connection = await Workbench.connect("http://127.0.0.1:8811")
   build = await connection.client.get("build")

## 看板

.. code-block:: python

   board = await bench.client.get("board")
   (await board.snapshot()).to_dict()

一个 kernel 一行：此刻的状态、最近一格、几个监视在跑，以及这一生的内存（工作集）与 CPU，守护者每 2 秒读一遍。浏览器打开
门的地址，看板就是一张随时刷新的表。
