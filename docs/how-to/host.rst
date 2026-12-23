# 托管守护者，领 kernel

守护者是一个宿主持有的应用。在 IPython 里交给 Hypermorph 的 Workbench 托管：它住在 Workbench 自己的线程里，跨格子活着，托管它的
kernel 跑一个阻塞的格子，它照常读消息、照常回答。loommux 是 workbench 工作区的成员，任何一个 workbench kernel 里都能直接托管。

.. code-block:: python

   from functools import partial

   from hypermorph import Workbench
   import loommux

   bench = await Workbench.start()
   door = await bench.serve(port=8811, app=loommux.create_app)
   await bench.enter(partial(loommux.daemon, url=door.address))

门的地址上装的是 ``loommux.create_app`` 的全部：根地址是 loommux 的页面（先 ``just web`` 构建），``/inspector`` 是
Hypermorph 的检查器，``POST /kernels/{kernel}/cell``、``/look`` 与 ``/wait`` 替隔着网络的读者等、交回醒来那一页（见“看 Agent
读到的那一页”），其余是对象协议。不给 ``app`` 时地址上只有检查器与对象协议。

宿主只会说 MCP 的 Agent 要连 ``/mcp/`` 时，造一个 MCP 门，同一个对象交给门与守护者两边（``loommux serve`` 总带着它；
怎样连见下文“让只会说 MCP 的宿主连上”，Agent 怎样用见“宿主只会说 MCP 时：MCP 门”）：

.. code-block:: python

   mcp = loommux.McpDoor()
   door = await bench.serve(port=8811, app=partial(loommux.create_app, mcp=mcp))
   await bench.enter(partial(loommux.daemon, url=door.address, mcp=mcp))

门先开，它的地址（``door.address``）绑给守护者：守护者拉起每个 kernel 时把地址与 kernel 的号写进它的环境，kernel 里连回
守护者、管别的 kernel 就靠它们。不需要门时写 ``await bench.enter(loommux.daemon)``，kernel 里就没有地址。

每个 kernel 开机与重启时都要执行的文件（例如体征），用 ``functools.partial`` 绑给 ``daemon`` 的 ``startup``：

.. code-block:: python

   await bench.enter(partial(loommux.daemon, url=door.address, startup=["/home/t103o/workbench/.loommux/startup/00-vitals.ipy"]))

## 领一个 kernel

.. code-block:: python

   daemon = await bench.client.get("daemon")
   number = await daemon.create("跑 x 的测试", cwd="/home/t103o/workbench/projects/x")   # 交回守护者发的号，比如 "1"
   build = await bench.client.get(number)      # 号就是身份
   await loommux.wait(build, loommux.is_idle, done_within=30)

``create`` 立即返回发出的号，kernel 这时在启动中；等到空闲再交格子。号按申请的先后发，回收了的不再发；第一个参数是这台
kernel 在做什么，一行，写在它的 ``description`` 上，不参与寻址。进程起不来时 kernel 变成“没能启动”，原因在它的 ``error`` 里。

### 一组 kernel

一个人手上的几台 kernel 可以放进一组：创建时说放进哪个 kernel 的组，孩子的号在它名下另起。

.. code-block:: python

   test = await bench.client.get(await daemon.create("跑测试", parent=number))   # 号是 1/1：完整的号

``build`` 被回收时，它组里的 kernel（连同组里的组）随之回收；它重启、进程自己退出时，组里的照常。
要放进的那个 kernel 不在或正在回收时，``create`` 拒收并说清楚。看板上组里的行缩在父 kernel 下面；筛选判一行时看它整组
（下文“回收没人用的 kernel”）。

## 重启、回收与关掉守护者

``await build.restart()`` 重启：变量与监视随旧进程消失，这一生派生的进程一起收掉，这一生的历史随之删掉。``await build.recycle()``
回收：进程停下，对象离开目录，等它的人以 ``ended`` 醒来。``await bench.aclose()`` 关掉守护者，收掉它拉起的全部 kernel。三样都让里面的先收尾：监视的
``finally``、``atexit`` 跑得到，没写完的文件写完；平时不到一秒，不听劝的至多约 4 秒，照旧一个不剩。
守护者来不及收尾就消失时（被强杀，或宿主不经 ``aclose`` 退出），每一生自己收掉自己。

守护者跑着时改了 loommux 的源码、或升级了它，此后拉起的 kernel 仍用守护者启动时的那一份。只在 kernel 里跑的那一半（``in_kernel/``）变了，不必重启守护者，说一声：

.. code-block:: sh

   loommux daemon refresh-code

在 kernel 里是 ``await (await Kernels.get("daemon")).refresh_code()``。此后拉起与重启的用新的，正在跑的不动。守护者与 kernel 照同一份说话的约定也变了时它拒绝，那就重启守护者；
新的一份起不来时也拒绝，原来的照常用。此刻用的是哪一份，看 ``daemon`` 的 ``code`` 或页面设置的“关于”。

## 隔着网络用同一个守护者

守护进程是 ``loommux serve``（或 ``python -m loommux serve``）。它的值写在配置目录里：从工作目录往上找最近的
``.loommux/``，或 ``--config DIR`` 点名一个；没有时听 ``127.0.0.1:8811``。``loommux init`` 建一个带注释的：

.. code-block:: sh

   loommux init            # 在这里建 .loommux/：config.py（每一项都注释着）、startup/、.gitignore
   loommux serve           # 往上找到它

``config.py`` 里写听在哪里（``host``、``port``）、自动回收的初值（``recycle_when``）、终端日志的级别与日志文件的去处
（``log_level``、``log_dir``、``log_keep_days``，文件默认在 ``.loommux/logs/daemon.jsonl``，按天滚动）；``startup/`` 里放开机文件。
写错一个名字或值，守护进程不启动，原因写在 stderr。托管它的程序写一个 ``port = 0`` 的配置目录，加 ``--announce``：开始听以后
往标准输出报一行实际地址。在这棵树里敲的命令行也从同一个目录读守护者听在哪里。地址上装的与上面开门时一样。守护进程
卡住、不答请求时，``kill -USR1 <进程号>`` 把它所有线程的栈打到标准错误，进程照常跑：从那里看它卡在哪里。守护进程
把自己的地址交给每个 kernel：听在回环或某个具体地址上时，就是报出的那一行；听在通配地址（``0.0.0.0``、``::``）上时，
交的是对应的回环地址（``127.0.0.1``、``[::1]``），kernel 与守护者总在同一台电脑上。另一个 Python 程序连进来，句柄的写法相同：

.. code-block:: python

   connection = await Workbench.connect("http://127.0.0.1:8811")
   build = await connection.client.get("1")

## 让只会说 MCP 的宿主连上

守护者开着（``loommux serve``，默认听 ``127.0.0.1:8811``，MCP 门总带着）。在 Claude Code 里登记它：

.. code-block:: sh

   claude mcp add --transport http loommux http://127.0.0.1:8811/mcp/

或者写进项目的 ``.mcp.json``：

.. code-block:: json

   {"mcpServers": {"loommux": {"type": "http", "url": "http://127.0.0.1:8811/mcp/"}}}

IPython 里托管的守护者要自己造一个 MCP 门交给门与守护者两边（本篇开头）。

## 看板

.. code-block:: python

   board = await bench.client.get("board")
   (await board.snapshot()).to_dict()

一个 kernel 一行：此刻的状态、最后操作、最近一格、几个监视在跑、这一家的在场（``attendees``、``last_seen``，见下文“在场”），
以及这一生的内存（工作集）与 CPU，守护者每 2 秒读一遍。
浏览器打开门的地址，“Kernel”那一页就是这张随时刷新的表，点一行进到那一台的页面。页头右边依次是：

* 搜索：写号得到它与它那一组，写描述里的几个字也行。
* 清理闲置：写最后操作超过多少分钟、会话断开超过多少分钟、在跑的怎样对待，下面当场列出合条件的各台，勾着的一起回收，逐台说收了没有。
* 新建：写描述，要时再写工作目录与放进哪一组。

每一行前面的勾：勾几台，底边浮出“回收…”，点它先列出是哪几台，再按一次一起收；勾了父 kernel，它的孩子随它走。有人刚用过的不收，
写着为什么。

表头点着排。自动回收在设置页的“自动回收”，解释器、开机文件与地址在“关于”。最下面的状态栏哪一页都有：连上没有、几台在跑（监视在跑的也算）、
这台机器还有多少内存。

## 回收没人用的 kernel

每个 kernel 记着最后一次被操作的时刻（``touched``）：申请、交一格、看一眼、中断、重启、回收时写下；观察、翻历史与 kernel
自己的动静（输出、格子跑完、监视结束）不算。看板每一行带着它，还带着 ``running``：一格、一眼或一个监视在跑。哪些该收写成一个
筛选，问看板的 ``select``：下面挑出最后操作超过 30 分钟、又不在跑的，逐个收掉：

.. code-block:: python

   idle = {"idle_minutes": 30, "away_minutes": None, "running": "exclude"}     # 在跑的也收写 "include"，只收在跑的写 "only"
   for pick in await board.select("undeclared", idle):    # 没人声明过在场的一组；另一组见下文“在场”
       try:
           await (await bench.client.get(pick["name"])).recycle(seen=pick["touched"])
       except loommux.OperatedSinceError as refused:
           print(pick["name"], refused)   # 你看到以后又有人用过它

``seen`` 带上你看到的最后操作：这期间有人用过它，kernel 拒绝回收（``OperatedSinceError``），什么都不改。不给 ``seen`` 就是
无条件回收。``idle_minutes`` 写 None 是不按时间。页面上的清理闲置做的是同一件事，问的是同一条规则。

### 在场

使用者可以对守护者说“我还在，别收”：在场簿（对象 ``presence``）上点一下 ``heartbeat``。它是给管理员的信号，``seen`` 不核它。于是看板分成两组：有人声明过在场的一家
（``declared``，行上的 ``last_seen`` 不是 None）与没有的（``undeclared``）。没声明过是没有信号，不是人走了。在场按一家算——
号的第一节相同的那些：主刀按住自己的主 kernel，整家都算在。有声明的一组看离开多久：

.. code-block:: python

   presence = await bench.client.get("presence")
   await presence.heartbeat("1")                         # 点一下；半分钟一次就够
   away = {"idle_minutes": None, "away_minutes": 30, "running": "exclude"}   # 这一家没人按住、离开超过 30 分钟
   await board.select("declared", away)

``away_minutes`` 只对 ``declared`` 一组：对 ``undeclared`` 写了它，守护者拒收（``loommux.AwayUndeclaredError``）。两项时间
都写是“且”。

常驻的参与者（MCP 门、挂在后台的进程）不必定时点：按住门上的 ``POST /kernels/{kernel}/attend``，连接开着就算有人在，断开的
那一刻就算走了，不用它说一声“松开”。命令行是 ``loommux attend 1 &``，curl 是
``curl -N -X POST http://127.0.0.1:8811/kernels/1/attend``。kernel 被回收时，按住的一方收到一条 ``ended``，连接随之结束。

有组的 kernel 按整组判：收掉它会带走整组，所以它的最后操作取组里最晚的那一次，组里有一个在跑就算在跑。主刀的主 kernel
闲着、组里的测试 kernel 刚被用过，主 kernel 就不合；组里某一台被忘了，它自己那一行照样合上。

### 自动回收

自动回收就是把筛选存下来，每组至多一条，由守护者一直照着收，默认关。托管时打开：
``partial(loommux.daemon, recycle_when={"undeclared": {"idle_minutes": 180, "away_minutes": None, "running": "exclude"}, "declared": {"idle_minutes": None, "away_minutes": 30, "running": "exclude"}})``，
或守护进程的 ``config.py`` 里写同一个字典 ``recycle_when = {…}``；运行中在设置页上改，或者
``await daemon.set_recycle_when("declared", 筛选)`` 换掉一组的那一条，``await daemon.set_recycle_when("declared")`` 关掉它。
存下来的筛选必须写时间：没有时间，每个 kernel 一申请就合上，守护者拒收（``loommux.TimelessPolicyError``）。守护者
用 ``recycle(seen=)`` 去收。没声明的一组只看最后操作：从不踩的 Agent 等人回话时手上的 kernel，到期照收；在场是信号不是
保证，看到“离开 40 分钟”以后那位 Agent 回来了，照收。电脑睡了一夜，醒来时超过时限的在那一刻被收。
