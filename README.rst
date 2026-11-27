===========
kernel-wait
===========

格子只启动，等待在别处。

kernel-wait 是一个守护者：一个 Python 对象，按名字拉起与收掉 IPython kernel，把每个 kernel 发出的消息归成"此刻"的
样子，摆几个立即返回的按钮。格子在 kernel 里登记它关心的事（监视），登记完就结束；想等的一方在 kernel 之外观察，
自己定唤醒条件与闹钟，放弃等待就是走开。

kernel 的每一生（拉起或重启一次）放在 systemd 用户实例的一个 scope 里：重启、回收或关掉守护者时，这一生派生的
全部进程一起收掉，逃出进程组的开发服务器、双重 fork 出来的进程也在内。
守护者被强杀、来不及收尾时，每一生里的守夜人自己收掉这一生。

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
   seen = await kernel_wait.look(build, "progress")                             # 看一眼：走子壳，前台忙着照样看，不进历史
   woke = await kernel_wait.wait(build, kernel_wait.watch_finished("test"), timeout=900, silence=120,
                                 on=kernel_wait.watch_part("test"))   # 静默只看这个监视
   woke.reason, woke.output

   # 格子头：提交与等待写在一起。这一格登记完监视就结束，这一次调用等到 test 结束才回来；
   # 程序里同样的说法是 cell(build, source, watches=("test",), timeout=900, silence=120)。
   woke = await kernel_wait.cell(build, "%%kernel_wait --watch test --wait 900 --silence 120\n"
                                        "watches.start('test', run_tests())")
   woke          # 醒来那一页：这一格与点名的监视，最后是 <notice> 信封里环境的话

   # 醒来那一页交付有上界：看得见的字 8,192 个 o200k token 以内整段给，超了换成提示语；原文整段留在状态与历史里。
   # 要一次读完，交的时候说：格子头 --full-output，或 cell(..., full_output=True)；监视在登记时说。
   woke = await kernel_wait.cell(build, "%%kernel_wait --full-output\nprint(report)")

   await build.history()                               # 翻这一生的历史：每一格的输入与完整输出，kernel 忙着、崩了也翻得到
   await build.history(3, 5)                           # 按格子号（In[3] 到 In[5]）
   await build.history(ticket="cell-7")                # 按票号：被后来的格子覆盖了的那一格

   board = await bench.client.get("board")             # 看板：守护者每 2 秒读一遍每一生的 cgroup，一个 kernel 一行
   (await board.snapshot()).to_dict()

另一个 Python 程序用 ``await Workbench.connect("http://127.0.0.1:8811")`` 连进来，取得同样的句柄。

kernel 里（格子里或看一眼）：

.. code-block:: python

   Outputs[7].splitlines()[-40:]                        # In[7] 看得见的全部输出；正在跑的那一格读到它此刻打到的地方
   [line for line in Outputs[7].splitlines() if "FAILED" in line]
   Outputs.raw(7)                                       # 原样，带着转义码

   watches.start("test", run_tests(), full_output=True) # 等它的人醒来，那一页整段交付它的输出

   from kernel_wait import speaker
   say = speaker("训练进度", budget=50_000)              # 环境的话：每个说话者每格默认 8,192 token，要说长话就登记
   say("epoch 3/10 …")                                  # 说超了，这一格它的话换成指出说话与登记地方的报告


这一生的历史
============

kernel 里的 IPython 把每一格的输入写进这一生的历史库，kernel 里的记录器把它的完整输出（打印的、报错的回溯、展示的
文字）写在一旁；守护者在 kernel 外面读它，所以前台忙着、卡住、进程已经退出时都翻得到，翻的时候不打扰前台。

历史随这一生：重启、回收、关掉守护者时删掉。要留下，在那之前自己导出：这一生里它就是这个 kernel 在守护者临时目录
里的 ``history.sqlite``\ （格子里 ``get_ipython().history_manager.hist_file`` 说出它在哪里），用 IPython 的
``HistoryAccessor`` 或 SQLite 读；要可写地打开，进程死在写库中途时留下的日志要先回滚。

kernel 里的 ``%history -o`` 读当前这一生时走 IPython 的内存，只有表达式的结果；完整的输出在 ``history`` 里，kernel 里
读 ``Outputs[n]``\ （看得见的字）与 ``Outputs.raw(n)``\ （原样），切片、搜索都用 Python。后台线程
在一格结束以后才打印的内容，归到最近一次请求（后来的一格，或一眼）；要它留在起它的那一格，在线程里先调
``get_ipython().set_thread_parent(parent)``\ （``parent`` 是那一格里 ``get_ipython().get_parent()`` 取到的）。


跑起来
======

.. code-block:: sh

   just story   # 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
   just check   # ruff format、ruff check、basedpyright、pytest、文档（docparts 读 docs/，docutils 校验 README）
   just serve   # 守护进程：http://127.0.0.1:8811/ 是检查器

项目自带环境（``.venv``\ ，Python 3.13.16），不属于 workbench 的 uv 工作区；Hypermorph 以可编辑的路径依赖引入
（\ ``../../playground/Hypermorph``\ ）。kernel 经 ``systemd-run --user --scope`` 启动，要 systemd 用户实例在运行（cgroup v2）。
只在 Linux（WSL2）上跑过。


维护
====

在 IPython kernel 里接着干这个项目：kernel 新开或重启以后
``%run /home/t103o/workbench/poc/kernel-wait/maintenance/workbench.ipy``\ ，它重建路径、命令对象、受检提交与上游
订阅。设计与规格在 ``docs/``\ ：先读 ``docs/explanation/design.rst``\ （为什么是这个形状），再查 ``docs/reference/spec.rst``\ 。

订阅的是 kernel-wait 还在等的上游讨论串：修好以后这里有东西要删或要改的那几个，每一条为什么在等写在配方里。哪一个
有了动静，单元格末尾提醒一行，并指到工作区里引用它的地方，所以文档与代码里引用上游写完整链接。


文件
====

.. code-block:: text

   docs/explanation/design.rst            为什么是这个形状
   docs/reference/spec.rst              规格：对象、命令、消息、等待
   maintenance/workbench.ipy  工作台配方：kernel 新开或重启以后 %run 它；上游订阅的名单
   src/kernel_wait/
       application.py         守护者：托管它的应用 daemon()、daemon 对象、每个 kernel 的监督与看板的读数
       kernel.py              kernel 对象：此刻的状态、命令与守卫
       board.py               看板：各 kernel 此刻占多少资源
       events.py              读者交给 kernel 对象的事件
       reader.py              读者：把 Jupyter 消息译成事件
       process.py             一个 kernel 进程：在自己的 scope 里启动、执行、重启、停下并收掉这一生、等它退出
       watches.py             kernel 里的监视登记处（IPython 扩展）
       wakeup.py              kernel 里：让 SIGINT 叫醒事件循环（IPython 扩展）
       underscore.py          kernel 里：看一眼不改 _（IPython 扩展）
       history.py             kernel 里：把每一格的完整输出写进这一生的历史库，Outputs 读它（IPython 扩展）
       lifeline.py            kernel 里：守护者不在了，这一生自己收掉（IPython 扩展；当脚本运行时就是守夜人）
       sideband.py            旁路消息：kernel 对守护者说的控制话；环境的话（notify、speaker），kernel 里补上说话的地方（IPython 扩展）
       header.py              格子头 %%kernel_wait：语法；kernel 里化掉它（IPython 扩展）
       waiting.py             观察者的等：wait、cell、look 与唤醒条件；cell 被覆盖时从历史取回自己那一格
       __main__.py            守护进程入口
   story/journey.py           旅程
   story/environment.ipy      旅程用的环境：开机文件，格子跑久了就经旁路说一句
   tests/
       test_package.py        包的公开名字：导入子模块不改变它们指的东西
       test_reader.py         读者的翻译：拿消息字典喂 Translator
       test_kernel.py         kernel 对象：守卫的原话、状态的流转、槽位的覆盖、旧一生的结论
       test_board.py          看板：投影怎样成行，读数怎样按第几次拉起落到行上
       test_waiting.py        等待的四种醒法
       test_header.py         格子头：语法、kernel 里的转换
       test_supervision.py    监督看已经提交的状态：回滚的 submit 不执行（真 kernel）
       test_reaping.py        一生一个 cgroup：重启、回收、守护者退出收掉逃出进程组的派生进程（真 kernel）
       test_interrupt.py      中断只打前台：监视起的子进程活着，异步格子的中断立即生效（真 kernel）
       test_look.py           看一眼：前台忙着照样回答、不留痕迹，先跑的一眼不夺走唤醒（真 kernel）
       test_cell_watches.py   cell 等这一格登记的监视，旧的同名监视叫不醒它（真 kernel）
       test_underscore.py     看一眼不改 _，前台恰好设下的 _ 留着
       test_readings.py       看板的读数：这一生 cgroup 的工作集（真 kernel）
       test_entry.py          守护进程的入口：--port 0 --announce 报出的地址已经连得上（真守护进程）
       test_life_history.py   每一生一个历史库：不写共用库，重启、回收删掉，进程退出留着（真 kernel）
       test_history_outputs.py  记录器：每一格的完整输出与 kernel 对象的 output 相同，一眼、监视、环境的话不进（真 kernel）
       test_history_command.py  history 命令：按号、按票、守卫，忙着与进程退出以后照样翻（真 kernel）
       test_outputs.py        Outputs：紧接着读上一格一次不缺，看一眼读正在跑的那一格，原样与看得见的字（真 kernel）
       test_notices.py        环境的话越过上界：报告指到说话与登记的地方（真 kernel）
       test_lifeline.py       守护者不在了，这一生自己收掉：守护进程被 SIGKILL、守护者死在启动期间、每一生一个守夜人（真守护进程）
