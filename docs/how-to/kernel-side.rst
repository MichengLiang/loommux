# kernel 里：监视、环境的话与别的 kernel

## 登记监视

kernel 的命名空间里有 ``watches``：

.. code-block:: python

   watches.start("pipeline", pipeline.run())
   watches.start("ready", pipeline.ready.wait())
   watches.start("test", external("uv", "run", "pytest", "-q"), full_output=True);   # external 见下一节
   watches["ready"].cancel()                    # 格子与看一眼里都可以
   watches                                      # 各监视的名字与状态

登记的那一行若是格子的最后一行，末尾写分号：``watches.start`` 交回 ``Watch``，IPython 照常把它显示成这一格的输出，而监视的
状态在等它的那一页上另有一段。

监视作为 kernel 事件循环上的任务运行：格子登记完它就结束，等它的一方在 kernel 之外等（交那一格的 ``cell`` 等它登记的，
或之后 ``wait`` 点名）。它打印的、展示的与不为 None 的返回值进它自己的输出，与格子的分开。长时间的同步工作放进线程或
子进程：同步阻塞会占住事件循环，所有监视随之停住。

### 监视里跑长时间的外部命令

测试、构建、训练这类外部命令，在事件循环上开子进程，输出随到随打印。它们进这个监视的输出；监视被取消时，子进程随之
收掉：

.. code-block:: python

   import subprocess, anyio
   from anyio.streams.text import TextReceiveStream

   async def external(*command):
       async with await anyio.open_process(command, stderr=subprocess.STDOUT) as process:
           async for chunk in TextReceiveStream(process.stdout):
               print(chunk, end="")
       return process.returncode

   watches.start("test", external("uv", "run", "pytest", "-q"), full_output=True);

退出码是返回值，在它输出的最后一行。交这一格的调用就在等它，之后接着等，``wait`` 点名 ``test``；还在跑时
那一页是最后 5 行，就是进度。不在线程里跑 ``subprocess.run`` 再打印：线程没有自己的父消息上下文，起它的那一格结束以后它的
打印归到最近一次请求（后来的一格，或一眼），不进这个监视。

取消写 ``watches["test"].cancel()``，前台正忙时在看一眼里写。取消在事件循环上生效：前台这一格若同步阻塞（``time.sleep``、
一个跑很久的同步函数），事件循环被它占着，监视停在原地，取消也要等这一格结束才落地；前台的长活写成 ``await`` 的就不占。

## 环境的话

开机文件装进 kernel 的环境（体征这样的工具）对使用者说话：

.. code-block:: python

   from loommux import notify, speaker

   notify("⚠ 可用内存跌破 2G")
   say = speaker("训练进度", budget=50_000)
   say("epoch 3/10 …")

说的话进 kernel 对象的 ``notices``，醒来那一页装在 ``<notice>`` 信封里，不混进格子的输出。一个说话者在一格里默认至多说 8,192
token，要说长话就先用 ``speaker`` 登记上界；越过上界时，它在这一格说的话换成一份报告，像 traceback 一样列出说话与登记的地方。
环境的代码也可以不导入 loommux，照 workbench 的 notice 约定发一条展示消息（MIME 类型 ``application/vnd.workbench.notice``），
体征就是这样发的。

## 管别的 kernel：Kernels

kernel 的命名空间里有 ``Kernels``，连回托管这个 kernel 的守护者。用的还是那一套句柄与 ``loommux.cell``、``look``、``wait``：

.. code-block:: python

   import loommux

   build = await Kernels.create("跑测试")                   # 一句描述；工作目录省略时取这个 kernel 此刻的
   await loommux.wait(build, loommux.is_idle, timeout=30)
   woke = await loommux.cell(build, "import pytest; pytest.main(['-q'])")
   board = await Kernels.get("board")
   Kernels.id                                              # 这个 kernel 自己的号；build 的号在 build.descriptor.object_id
   await Kernels.set_description("跑全量测试")              # 任务变了，改一句这个 kernel 的描述；号不变
   await build.set_description("跑 docparts 的测试")         # 改别的 kernel 的，用它的句柄

在一格里等另一个 kernel，这个 kernel 的主壳就在这一格里忙着。要它空着，把等待登记成监视，再在外面等这个监视：

.. code-block:: python

   watches.start("build", loommux.cell(build, "import pytest; pytest.main(['-q'])", timeout=900, silence=120));

``build`` 醒来那一页就是这个监视的输出；交这一格的调用就在等这个监视，醒来就看得到它。中断等待的那一格只是
不等了，``build`` 照常跑；要停下它，``await build.interrupt()``。

领来的 kernel 是守护者的孩子，不在这个 kernel 这一生的边界里。上面那样不说组，它就是顶层的：守护者按申请的先后发给它下一个
号，它不随这个 kernel 回收，用完 ``await build.recycle()``。要它归自己，创建时说：

.. code-block:: python

   build = await Kernels.create("跑测试", parent=Kernels.id)   # 号在这个 kernel 名下另起，例如 7/1

它进了这个 kernel 的组：这个 kernel 被回收时它随之回收，重启时不受影响。访问它写完整的号（``await Kernels.get("7/1")``，
格子头写 ``--kernel 7/1``），在命令行上也一样。``Kernels`` 要守护者
交出了地址：``loommux serve`` 总会交，IPython 里托管时见“托管守护者，领 kernel”。
