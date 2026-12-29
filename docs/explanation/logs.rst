# 日志：发生过什么，写给看守的人与复盘的人

kernel 对象与看板给的是此刻（:ref:`各归其位`）；日志给经过：守护者与每一生从起来到此刻发生过什么、为什么，每一次请求的
结局。这一篇推它的形状：写什么、一条记录长什么样、两种进程怎样汇成一条流、出口怎样配。落盘留给下一步，形状先为它备好。


## 服务于谁

* 看守守护进程的人：终端前的人，或托管它的一方（shellwork、小汤）。现场排查：kernel 为什么起不来、它是被按了回收还是被
  自动回收、后台哪里崩了、某台 kernel 上刚才撞上了什么。
* 复盘的人：隔一个周期，把一段时间的记录拿来看 Agent 实际怎样用（小亮 2026-12-02 定下的目的）：哪些请求被拒、为什么；
  闹钟响得准不准；输出被省略以后有没有走对路；格子头写错几次；等的人有没有在拿到那一页之前走开；哪台 kernel 卡在哪里。
  读的是很多天、很多个 Agent 的记录，先按事件、按 kernel 分组计数，再挑出一台 kernel 的一段顺着读。

日志不替另外三位读者说话，他们各有自己的家：调用方要这一下成没成（异常、HTTP 错误、退出码）；读醒来那一页的 Agent 要
环境里的动静（``<notice>``，:ref:`环境的话：信封、上界与来源`）；看页面的人要此刻（对象状态）。


## 约束

下面每一条都出自实测或源码，推出的形状由它们推出。标“2026-12-02 评审实测”的，原型与记录在那次方案评审的回信里（ipykernel 7.4.0、
jupyter_client 8.10.0、anycorn 0.20.1、fastmcp 3.4.7）。

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - 事实
     - 对设计的约束
   * - loommux 原来一行日志也没有，``serve`` 不配置 ``logging``。Hypermorph 照惯例各模块 ``getLogger(__name__)``、由宿主配置
       （它自己的 ``daemon/__main__.py`` 里 ``basicConfig``）；没配时 INFO 丢掉，WARNING 以上走 ``logging`` 的兜底处理器，只剩一句话，
       没有时间与出处。服务器库（Anycorn）自带错误日志的处理器：根上再配一个，它的每一句打两遍；把它的 ``errorlog`` 换成
       ``logging.getLogger("anycorn.error")`` 只出一遍；访问日志 Hypermorph 已经关了（2026-12-02 评审实测）
     - 守护进程的入口配置一次；依赖库说的话收进同一条流、同一个格式
   * - kernel 里的 ``sys.stderr`` 是 ipykernel 的 ``OutStream``：写进去的走 IOPub，进格子的输出，不到进程的 fd 2。kernel 里的线程崩了，
       回溯进的是此刻那一格的输出，格子结束以后崩的进上一格的历史；kernel 里一个写 ``sys.stderr`` 的 logging 处理器，写的也是格子
       输出。写 fd 2 的（``os.write(2, …)``、子进程的 stderr、ipykernel 自己的应用日志）既到守护者继承来的 stderr，也被 ipykernel 的
       fd 捕获收进格子输出（2026-12-02 评审实测）
     - kernel 的日志另开一条通道，不走 stderr：走 stderr，要么进了格子的输出，要么同时污染格子的输出与 Agent 读到的那一页
   * - 守护者给 kernel 一根专用管道（``os.pipe``，写端经 ``pass_fds`` 交给 kernel，fd 号放进环境）：经 ``systemd-run --scope`` 拉起
       照样通；重启时旧管道读到结尾、新管道接上；读端消失时写端得到 EPIPE，kernel 不卡。接 fd 2 当管道则不行：读端消失以后
       ipykernel 的 fd 捕获线程卡住，之后每一格都超时（2026-12-02 评审实测）
     - kernel 的记录走专用管道；fd 2 照旧继承，不接管道
   * - 失败现在只写进对象状态的一句话（kernel 对象的 ``error``，只有 ``_failed`` 与 ``_died`` 两处写），回溯只在监督的 ``_launch``
       里还在（``keeper/life/supervision.py``）
     - 对象说此刻；经过与回溯在事情发生、回溯还在的地方另记
   * - 后台有活儿没人等：每个 kernel 的看护与读者、目录、自动回收、MCP 会话的清理；kernel 里的记录线程、监视、守夜人。几处
       ``except`` 悄悄吞掉：自动回收被拒（``keeper/housekeeping/recycling.py``）、等不到这一生的 scope（``keeper/life/process.py`` 的
       ``_settled``）、守夜人没起（``in_kernel/lifeline.py`` 两处 ``return``）
     - 没有调用方的失败写进日志，悄悄吞掉的改成说一行。Hypermorph 的规矩相同：来源以错误结束、那一刻没有等待者时写进日志，
       收束时的失败以 ERROR 写下（Hypermorph 的 ``docs/explanation/design-direction.rst``）
   * - 复盘要分组计数：按事件、kernel、时间窗
     - 一条记录是稳定的事件名加字段，一句话只给人看；事件名、字段与取值登记在一处，复盘的查询照它写
   * - 复盘要串起一段工作的经过。业务里的单位是 kernel：大家各领自己的 kernel，申请时写一句描述这次任务；Agent
       没有稳定的名字，分身、伙伴各是一个临时的化名，loommux 的命令也从不收调用方（小亮 2026-12-02）
     - 记录按 kernel、第几次拉起、哪一格（票号）与门组织，这几样是复盘的分组键；连接上的署名是留着的关联位，眼下没有接进
       记录（“考虑过、因何不取”的“记下调用方”）
   * - kernel 的号只在守护者的这一次里唯一：守护者每次起来都从 ``1`` 数（:ref:`号与描述：号不变，描述可改`）；文件出口按天滚动，
       几次守护者的记录在同一个文件里
     - 文件里的每一条带上这是哪一次守护者，复盘按“这一次守护者、号”分组；号在做什么，看申请时与改描述时记下的描述
   * - 观察者在调用方的进程里跑：MCP 与路由的在守护者里，IPython 里 ``loommux.cell`` 的在调它的那个进程里
       （:ref:`等待属于观察者`）。闹钟（``done_within``、``longest_quiet``、点名的监视）由观察者读、观察者等（``observer/waiting.py``）；
       ``Kernel.submit`` 收源码、``full_output`` 与交格子那一次的两个预估，只为把它们转交进 kernel（:ref:`期限往里说一层`），之后
       ``wait`` 再写的闹钟守护者不知道
     - 每一次请求的结局与闹钟的有效值，由观察者在它所在的进程里记；守护者一侧记它收到的提交与这一格最后怎样
   * - 拒收的原因现在是中文的一句话，没有代码值（``keeper/kernel_object/kernel.py`` 的守卫：忙着、``starting``、``restarting``、``stopping``、
       ``dead``、``failed``；一眼另有“上一眼还在看”）；格子头的错有两种：语法不对、``--kernel`` 指的不是这一台。
       守卫在每次事务提交时重新求值（Hypermorph ``runtime/object.py``）；对象协议上的拒收，是 Hypermorph 在进入方法之前抛给调用方的
     - 拒收带一个稳定的代码值；在接住它的地方记（观察者、门的 ``except``），守卫里不写日志
   * - 醒来的原因是 ``Wakeup.reason``：``called``（有话到了），与 ``reached``、``ended``、``quiet``、``overdue``（照 Hypermorph 的 ``WaitReason``，到点的那一个在调它的
       那一层换了名字，:ref:`预估写成对工作的断言`）；一格的成败（``ok``、``error``、
       ``aborted``、``lost``）在它的状态里，不在醒来的原因里
     - 记录照实用这几个值，成败另一个字段
   * - 那一页省略输出、换成提示语，是画页时才判的（``observer/page.py`` 的 ``_delivered``），各扇门各画一次
     - 省略是一个单独的事件，在判的那一处写
   * - 观察者在交一格以后每 50 毫秒问一次历史（``observer/waiting.py``）；在场的心跳半分钟一次；体征每一格说一次话
     - 这几样按次数记会刷满日志：轮询不记，心跳不记，环境的话只记越过上界的
   * - stdout 有主：``--announce`` 的第一行是托管方读的地址（:ref:`守护者是一个宿主持有的应用`）
     - 日志写 stderr
   * - kernel 进程的根 logger 是使用者的：根上一旦有处理器，格子里的 ``logging.basicConfig`` 什么都不做，使用者的 ``logging.info``
       也会顺着根流出去（标准库 ``logging`` 的语义）
     - kernel 里的出口只挂在 ``loommux`` 这一支 logger 上、不往上传；根不碰
   * - ``contract`` 只用标准库与几个纯库（:ref:`代码住在哪里：按进程分包，合同守着方向`）
     - 记录的形状、事件目录与两种写法放 ``contract``，标准库的 ``logging`` 就够
   * - 要落盘、滚动，按周期复盘（小亮 2026-12-02）；守护者不存状态（:ref:`各归其位`）
     - 记录流的出口由宿主配置：一个终端出口，配置给了目录时再一个文件出口，记录本身不变。kernel 里的记录汇进守护者这一条流，
       才落得进同一处
   * - 格子的源码与输出在这一生的历史里，随这一生删掉（:ref:`这一生的历史`）
     - 日志不装内容：装进去就多了一份，落盘以后活得比历史长。只记大小、行数与格子头的选项
   * - ruff 现在没有开 ``BLE``、``LOG``、``G``（``pyproject.toml`` 的 ``select``）；源码里已有的 ``# noqa: BLE001`` 还没有生效
     - 开这三组规则，让写法由检查守着


## 推出的形状

### 一条记录：事件名、字段、一句话

一条记录有：时间（带时区）、级别、进程（守护者，或 ``kernel <号>``）、事件名、一句话、字段（键值），出错时连同回溯。

事件名是 ``范围.事件``，例如 ``kernel.launched``。事件登记在 ``contract/logs.py`` 的一张目录里：事件名、级别、一句话、字段名，
有取值表的字段连同取值。写日志的地方只给事件名与字段（``logs.event(logger, "kernel.launched", kernel=…, launch=…, pid=…)``），
级别与那一句话从目录里取。目录里没有的名字，运行时不抛（命令里抛会让事务回滚、把使用者的格子拒掉），记成 ``log``；
一条测试扫源码里每一处 ``logs.event``，名字都要在目录里。所以事件只有一份说法：复盘的查询、终端上的那句话、写日志的地方都照这一张目录。

依赖库自己说的话（Hypermorph、Anycorn、jupyter_client）没有事件名，记为 ``log``，带上它的 logger 名与原话。

同一条记录有两种写法：终端上人读的一行；JSON 一行，kernel 往守护者交、以后的文件出口都用它。两种写法都在 ``contract/logs.py``。

.. code-block:: text

   16:04:05.103 INFO    守护者      kernel.created      申请  kernel=3 description=验收 cwd=/home/t103o/workbench/projects/loommux
   16:04:05.286 INFO    守护者      kernel.launched     拉起  kernel=3 launch=1 pid=462648 python=3.13.16 ipython=9.19.1 seconds=0.562
   16:04:06.602 INFO    守护者      cell.request        交一格  kernel=3 door=route lines=3 done_within=1.0 longest_quiet=5.0 written=['done_within', 'longest_quiet'] ticket=cell-2 outcome=overdue seconds=1.004
   16:04:06.661 INFO    守护者      cell.request        交一格  kernel=3 door=route lines=1 done_within=10.0 longest_quiet=10.0 outcome=refused reason=busy busy_with=cell-2 seconds=0.001
   16:04:18.956 INFO    守护者      cell.request        交一格  kernel=3 door=route lines=2 done_within=30.0 longest_quiet=10.0 written=['done_within'] ticket=cell-4 outcome=abandoned seconds=0.95
   16:04:21.152 WARNING kernel 3    history.unrecorded  这一格的输出没记全  kernel=3 number=5
   Traceback (most recent call last): …
   16:04:21.291 WARNING 守护者      kernel.died         进程自己退出了  kernel=3 launch=1 code=-9

这几行取自 2026-12-02 实现以后的验收：起一个真守护进程，用命令行交格子、让一格被拒、让闹钟先响、让等的人走开（命令行在等的
时候被杀，那一格照常跑完）、让记录线程写库失败一次、``SIGKILL`` 一台 kernel、重启、回收、收掉守护进程，终端上每一行逐条对过
下面的目录。

### 写什么：事件目录的初版

**每一次请求一行结局。**观察者的三个入口（``cell``、``look``、``wait``）各在结束时写一行 ``cell.request``、``look.request``、
``wait.request``：一次请求一行，带全部字段（Brandur Leach 的 canonical log line）。成的、被拒的、等的人走开的都算：被拒与走开
正是复盘要数的“Agent 遇到了什么”。调用方已经收到的拒绝，不写回溯，只记代码。``cell`` 与 ``look`` 内部也等，写在对外的入口，
一次请求只写一次。

``outcome`` 的取值：``reached``、``ended``、``quiet``、``overdue``、``called``（醒来的原因，``Wakeup.reason``；2026-12-19 以前的日志里 ``overdue`` 写作 ``timeout``，数旧日志时两个都认）；``refused``（带 ``reason``）；
``abandoned``（等的人在拿到那一页之前走开：连接断了、MCP 取消、Ctrl+C）；``failed``（别的错交回了调用方，例如连不上守护者）。

写法：观察者的三个入口各包着一个私有的函数体（``_cell``、``_look``、``_wait``），入口在 ``finally`` 里写这一行，函数体一路
把闹钟的有效值与票号填进去；``cell`` 与 ``look`` 内部等的是 ``_wait``，所以一次请求只有一行。没有醒来就结束的，按接住的
异常定结局：``CommandUnavailableError`` 是 ``refused``，代码照拒收的那句话认回；格子头的两种错各是一个类型（``HeaderError``、
``KernelMismatchError``，都在 ``contract/header.py``，经对象协议到了调用方照样认得出类型）；取消与
``KeyboardInterrupt`` 是 ``abandoned``。MCP ``use`` 等新申请的 kernel 启动好，是门自己的事，不是使用者的一次 ``wait``：
它直接用 Hypermorph 的 ``wait``，不记。

### 每一件事的三样时间

复盘的人拿一行日志问三件事：几点在跑、活有多重、要不要挑出去。所以说一件事跑完了的每一行（``cell.finished``、``look.finished``、``watch.finished``、
``*.request``）都自己写全，不必拼别的行，也不必倒推：

* ``started`` 是开始，记录的时间是守护者记下它结束的那一刻，都是墙上的钟。平常与真正的结束只差几毫秒；恰好睡前结束、醒来才记下的那一件会差出一觉，要准的写
  ``started`` 加 ``seconds`` 加 ``asleep``。原来不写开始，有人就拿记录的时间减 ``seconds`` 去推。
* ``seconds`` 是干活的时间，不含睡着的那一段。``*.request`` 说的是等的人停在那里多久，同一个意思；门上先拒的没有停留，三样都不写。
* ``asleep`` 是中间睡着的秒数，睡过才有，平常为空。要挑掉跨过睡眠的，认它就行，不必拿 ``host.slept`` 去对。睡着指什么，见下面那一节的开头。

三样怎样得来，见 :ref:`时刻用墙上的钟，时长不算睡着的那一段`。请求由观察者自己量，它可能在别的进程里：开始与结束各读一次两只钟，差出来的满 5 秒就是睡着的。
``kernel.launched`` 与 ``kernel.ended`` 的 ``seconds`` 走单调钟，本来就不含睡眠；它们说的是几秒里的事，不写另外两样。

守护者在的时候电脑睡了一觉，另记一条 ``host.slept``：同样的写法，``started`` 是睡着以前最后一次对钟，至多早一秒；记录的时间是发现的那一刻，WSL 的钟对上以后不到一秒；``asleep`` 是睡了
多久。那时没有东西在跑，也看得出这一夜是睡过去的，不是没有人干活。

``reason`` 的取值。守卫的拒收经 Hypermorph 交到调用方时只剩一句话（``CommandUnavailableError.reason``，没有代码），经 HTTP
到了别的进程也只有这句话；所以交一格、看一眼被拒的那几句话连同代码只写在 ``contract/refusals.py`` 一处：守卫照代码说话
（``refusal("busy", busy_with=…)``），接住的地方照同一份模板认回代码与细节（``refused(那句话)``）。门在交给观察者之前就拒的，
由门用观察者的 ``refused_at_door`` 记同一种请求行。

.. list-table::
   :header-rows: 1
   :widths: 26 74

   * - reason
     - 什么时候
   * - ``busy``
     - 主壳正在执行另一格（另记 ``busy_with``：交进去、正占着主壳的那一格 ``In [3]``（与页上它那一段的标题 ``Out[3]`` 同号），还没有格子号时是票号；``cell.finished`` 两样都记，凭它对得上）
   * - ``glance_busy``
     - 上一眼还在看
   * - ``starting``、``restarting``、``stopping``、``dead``、``failed``
     - kernel 不在能交的状态
   * - ``header_syntax``、``header_kernel``
     - 格子头语法不对；``--kernel`` 指的不是这一台
   * - ``missing``
     - 没有这个 kernel
   * - ``no_default``、``default_gone``
     - MCP：会话还没有默认；默认的那台已经不在

.. list-table::
   :header-rows: 1
   :widths: 22 9 24 45

   * - 事件
     - 级别
     - 在哪里写
     - 字段
   * - ``cell.request``、``look.request``、``wait.request``
     - INFO
     - 观察者的三个对外入口；门上先拒的（MCP 读格子头挑 kernel、命令行本地解析选项、路由的 404）在门上写同一个事件
     - kernel、door、ticket、outcome、reason、started、seconds、asleep（:ref:`每一件事的三样时间`）、两个预估的有效值（done_within、longest_quiet）与写的人写了哪几个（written：没写的是默认的 10 秒，复盘只数写下的）、点名的监视、full_output、源码的行数。
       通用的 ``loommux.wait(handle, until)`` 等的不一定是 kernel，kernel 与 ticket 可以为空
   * - ``page.omitted``
     - INFO
     - ``observer/page.py`` 判省略的那一处（``_delivered``）
     - ticket、where（那一页上的坐标：``Out[3]``、``look-2``、``watch train``）、看得见的字有多少 token。画页的地方不知道是哪台
       kernel，同一进程里紧跟着的请求行有。各扇门各画一次，同一页在 IPython 里重显时也会再写，复盘按票号去重
   * - ``cell.submitted``、``look.submitted``
     - INFO
     - kernel 对象的 ``submit``、``look``
     - kernel、ticket、door、full_output、源码的行数；任何一扇门、任何一个进程来的提交都在这里
   * - ``cell.finished``、``look.finished``
     - INFO
     - kernel 对象（``_finished``、``_lose``）
     - kernel、ticket、格子号、status（``ok``、``error``、``aborted``、``lost``）、started、seconds、asleep
   * - ``watch.registered``、``watch.finished``
     - INFO
     - kernel 对象（监视的旁路事件，``_watch_event``；票号只有这里有）
     - kernel、name、登记它的票号、status（含 ``lost``）；结束的那一条另有 started、seconds、asleep
   * - ``kernel.created``、``kernel.create_refused``
     - INFO
     - daemon 对象的 ``create``
     - kernel（发出的号）、description、parent、cwd；被拒的没有号，记 parent、reason（``no_parent``、``no_directory``，与守护者正在退出的 ``leaving``）与写的 cwd
   * - ``kernel.described``
     - INFO
     - kernel 对象的 ``set_description``
     - kernel、description（改成的那一句）。复盘照号读到它在做什么：申请时的一句在 ``kernel.created``，此后每改一次一条
   * - ``letter.posted``
     - INFO
     - kernel 对象的 ``post``
     - kernel（收信的）、sender（寄信的那条连接的署名：一台 kernel 的号，或一个人的名字）。正文不记，同格子的源码；被拒的没有寄出，不记
   * - ``kernel.launched``
     - INFO
     - 监督的 ``_launch``（``launch`` 在每次拉起时更新，见 :ref:`哪台 kernel、走哪扇门：上下文自动带上`）
     - kernel、launch、pid、python、ipython、seconds。每一次拉起成功都是这一条，launch 大于 1 就是重启以后的那一生；两个版本
       是这一生的，复盘时看得出环境里的包哪天升级过
   * - ``kernel.restarted``
     - INFO
     - kernel 对象的 ``restart``（按下的那一刻）
     - kernel、door、新的 launch。监督的上下文里没有门：谁按的重启只在命令里知道
   * - ``kernel.launch_failed``
     - WARNING
     - 监督的 ``_launch``（回溯只在这里）
     - kernel、launch、stale（是否已有新的拉起）、stage、seconds、stage_seconds、error_type、process_state，见 :ref:`没能启动时只报一次`
   * - ``kernel.died``
     - WARNING
     - 监督（进程自己退出）
     - kernel、launch、退出码
   * - ``kernel.boundary_missing``
     - WARNING
     - ``keeper/life/process.py`` 的 ``_settled`` 等不到
     - kernel、launch：认不出这一生的边界（Linux 上是它的 scope），回收时可能漏进程
   * - ``kernel.unread``
     - WARNING
     - 看板的来源（``keeper/housekeeping/readings.py``）
     - kernel、launch、回溯：这一台的用量读不出，看板上留着它上一次的读数。一直读不出只写一条，读出来过再坏才再写（:ref:`一台出错，只淹这一台`）
   * - ``kernel.interrupted``、``kernel.recycled``
     - INFO
     - kernel 对象的 ``interrupt``、``recycle``
     - kernel、door。回收命令不知道是谁、为什么按的：为什么收在它前面的那一条（``recycle.auto``、``recycle.parent_gone``）
   * - ``kernel.ended``
     - INFO
     - ``keeper/life/process.py`` 的 ``_take_down``：重启、回收、守护者退出，收完各一条
     - kernel、launch（收掉的那一生，不是正要拉起的）；left：请 kernel 退出以后它自己走了没有，没有请过的为空（本来就不在、还没就绪、有人催守护者快走）；
       killed：强收时里面还剩几个，不算守夜人，数不出时为空；seconds：道别到收完。试开的那一生不记。总是等满期限的
       kernel，复盘时看得出来（:ref:`收掉以前先道别`）
   * - ``recycle.parent_gone``
     - INFO
     - 监督的 ``_follow_parent``（门设成 ``auto``）
     - kernel、parent：父 kernel 开始回收，或已经不在了，子 kernel 各一行，紧跟着它的 ``kernel.recycled``
   * - ``code.refreshed``、``code.refresh_refused``
     - INFO
     - daemon 对象的 ``refresh_code``
     - code（此后的那一句）；没换的记 reason（``keeper_outdated``：约定变了，要重启守护者；``broken``：不成语法，或试开没起来）与 said（说给调用方的那一句）。
       没有东西要换的不记
   * - ``recycle.policy``、``recycle.auto``、``recycle.skipped``
     - INFO
     - daemon 对象的 ``set_recycle_when`` 与守护者开机时的初值；``keeper/housekeeping/recycling.py``
     - group、filter；收了哪台、命中哪一组的哪条；没收的那台与 reason（``operated_since``：回收器看到以后有人用过它；
       ``recycling``：已经在回收；``gone``：已经不在）
   * - ``presence.held``、``presence.released``
     - INFO
     - ``door/attendance.py`` 的按住（门上的 ``attend``、MCP 门替会话按的，都经它）
     - kernel、door；心跳不记。复盘“为什么没被自动回收”看它
   * - ``notice.over_budget``
     - INFO
     - kernel 对象的 ``_hear``（``Correspondence`` 听到一句，交出刚越线的那一笔）
     - kernel、说话者、超了多少；没越线的话不记，内容不记
   * - ``mcp.session.opened``、``mcp.session.forgotten``、``mcp.default``
     - INFO
     - MCP 门
     - session；开始时另记对面自报的 client、version（``clientInfo`` 的名字与版本，没报时为空）与 protocol（它要说的那一版协议）；
       空闲多久以后忘掉（会话没有显式的结束，门在空闲以后才删它）；``use`` 设的默认 kernel
   * - ``mcp.protocol_tried``
     - INFO
     - MCP 门
     - client、version、protocol：客户端以 ``server/discover`` 问了一次，这扇门不说它那一版，它随后会退回 ``initialize``。这一次没有会话
   * - ``history.unrecorded``
     - WARNING
     - kernel 里的记录线程（``_guarded``）
     - number（不知道是哪一格时为空）、回溯。它同时用环境的话告诉了读那一页的 Agent（loommux#016）；两条各给各的读者
   * - ``cell.reply_supplied``
     - WARNING
     - kernel 里包住执行请求处理函数的那一层（``in_kernel/reply.py``）
     - number、landed（``before``：中断或异常落在正文之前；``after``：落在正文之后；``uncounted``：不计号的执行，例如看一眼，
       从格子号看不出正文跑没跑）、回溯。处理函数没发回执就结束了，kernel 补了一份，这一格以错误结束（:ref:`回执一定发出`，
       loommux#026）
   * - ``reader.skipped``
     - WARNING
     - 守护者的读者（``keeper/life/reader.py``）收到一条译不了的消息
     - kernel、launch、channel（``iopub``、``shell``）、msg_type、回溯。kernel 里跑的是使用者的代码，消息形状不对时跳过这一条
       接着读（:ref:`一台出错，只淹这一台`）；读那一页的 Agent 由记录器的 ``history.unrecorded`` 那句环境的话知道
   * - ``lifeline.absent``
     - WARNING
     - kernel 里的守夜人没起来的那两处
     - why：``no_daemon``（不知道守护者的进程号）；其余是平台交回的原因：``not_own_scope``（Linux：kernel 不在它自己的 scope 里，
       写 ``cgroup.kill`` 会收错）、``not_own_group``（进程树，Linux 与 macOS：kernel 不是它自己进程组的组长，对这个组发 SIGKILL 会收错）。
       守护者不在时这一生没有人收
   * - ``daemon.listening``、``daemon.stopping``、``daemon.stopped``
     - INFO
     - ``serving.py``、守护者的装配
     - 地址与日志的级别；收掉了几台 kernel。门不记：``serve`` 总是全开，记了也数不出什么。信号由 Hypermorph 接走，收尾的缘由
       看不到，不记
   * - ``host.slept``
     - INFO
     - 守护者对钟的那一处（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）
     - started、asleep：几点睡着、睡了多久；记录的时间是发现的那一刻
   * - ``daemon.unbound``
     - ERROR
     - ``serving.py``
     - url、reason（系统给的原因）。绑不上端口，守护进程不启动；不带回溯：它不是程序的错，是环境此刻的样子，多半是同一个配置
       已经有一台在听（:ref:`守护者是一个宿主持有的应用`）
   * - ``daemon.forced``
     - WARNING
     - ``serving.py``
     - 没有字段。收尾途中第三次停下请求，收尾没有走完，守护进程以 130 退出；被打断的收尾连带冒出的取消不另记 ``crash``
       （:ref:`守护者是一个宿主持有的应用`）
   * - ``crash``
     - ERROR
     - 两种进程的钩子；守护进程的入口；舱壁接住一台 kernel 的读者或看护出的错（这时这一台的这一生随之结束）
     - 哪条线程或哪个任务（看护任务的名字里有号），回溯
   * - ``log.dropped``
     - WARNING
     - 守护者读 kernel 管道的那一处
     - kernel、count：管道满时 kernel 那一侧丢了几条（随下一条交过来）
   * - ``log``
     - 依赖库给的
     - 依赖库自己说的话；kernel 管道里解不开的一行
     - logger 名，一句话是原话

目录是初版：动手时照实际的代码补，补的写进目录；名字一旦有了记录，复盘的查询就依赖它，改名照“不兼容”的规矩一次改完，旧名不留。
DEBUG 留给以后更细的事件，例如显式翻历史的 ``history`` 命令（观察者自己的轮询不算）。

### 没能启动时只报一次

申请子壳和查询版本走同一条控制通道，等不到回答都可能只得到一个没有正文的 ``Empty``。知道在等哪一件的是发请求的那一方，
所以守护者每次拉起都从头计时，在内存里记下每一步。成功仍只记 ``kernel.launched``；失败时，监督在收尾前写一条 ``kernel.launch_failed``，
把原始回溯留在日志的 ``traceback``，把失败阶段、本步耗时与原因写进这一生的 ``error``。使用者中途回收、取消了等待，不算启动失败。

* ``stage`` 是失败的那一步，依次可能是创建进程（``spawn``）、建立客户端和通信通道（``channels``）、等待 Jupyter 就绪（``ready``）、
  取得边界和守夜人信息（``boundary``）、申请子壳（``open_subshell``）、查询版本（``kernel_info``）。``ready`` 没等到不一定是进程没答，
  也可能是 IOPub 没接通。守护者只说是哪一步，不从异常文案猜里面的原因（loommux#068）。
* ``stage_seconds`` 按阶段名记已经走到的每一步耗时，``seconds`` 是这次拉起截至最后一步的总耗时。两者都用单调钟，单位是秒。
  就绪失败后另问一次平台能否建立所选边界，另列 ``recheck`` 用时，不替换 ``stage``。平台有更具体的原因时保留异常链；复查本身失败时只给原错加注。
* ``error_type`` 是交给监督的异常类型。``process_state`` 是清理前的观察：没有取得进程（``not_started``）、仍在（``alive``）、
  已退出（``exited``）或查不到（``unknown``）。平台只看不收尸，原因见 :ref:`这一生的边界`。

启动没有单独截取标准错误的例外：开机文件在就绪前就能执行使用者的代码，它写到 fd 2 的字不属于这份诊断。

### 哪台 kernel、走哪扇门：上下文自动带上

记录里的 kernel、launch 与 door 放在 ``contextvars`` 里（``contract/logs.py`` 的 ``KERNEL``、``LAUNCH``、``DOOR``），不靠每处手传：
``logs.event`` 写的那一刻把它们并进字段（手写的同名字段优先）；依赖库的记录由守护进程出口上的 ``logs.Context`` 过滤器在写出的
那一刻带上。取的都是写日志那个任务此刻的上下文。

* kernel 与 launch：看护任务开始时放 kernel；``launch`` 在每次拉起时更新（监督的重新拉起），不能在任务开头放一次就不管。
  kernel 对象的命令里写的事件手写 ``kernel=``（对象知道自己的号，命令在调用者的任务里执行，上下文里是门）。Hypermorph 在这台
  kernel 的看护任务里说的话，也就带上了号。kernel 管道交来的记录由读线程补上号。
* door：``protocol``（对象协议：IPython 里的 ``loommux`` 与 ``Kernels``、页面、检查器）、``route``（三条交回那一页的路由与按住）、
  ``mcp``、``auto``（自动回收）。门上一个纯 ASGI 的中间件按路径设 ``route`` 或 ``protocol``（评审实测：HTTP 与本地客户端都把它带进
  命令，Hypermorph 起任务时复制调用者的上下文；不用 Starlette 的 ``BaseHTTPMiddleware``，它把路由放进另一个任务）；MCP 的工具在会话
  自己的任务里执行、不经中间件，``_page``、``_press``、``_use`` 自己设；回收器设 ``auto``。观察者在别的进程里时上下文里没有门，它记
  ``protocol``：它走的就是对象协议。
* MCP 的会话号只在 ``mcp.*`` 那几条里：会话是 MCP 门里真有的东西，记着它的默认 kernel；它不是名字，也不进每一条使用的记录。
* 这是哪一次守护者：``daemon``，这一次守护进程起来的时刻。号只在这一次里唯一（:ref:`约束 <日志：发生过什么，写给看守的人与复盘的人::约束>`），
  文件出口按天滚动、几次守护者的记录同在一个文件里，所以文件出口的每一条都带上它，复盘按它与号分组。它在这一次里不变，
  是守护进程的常量，不放进 ``contextvars``，由文件出口的格式器写上。终端出口只属于这一次守护者，不印它。

### 对面是哪家客户端

复盘会问“这几台 kernel 是谁在用”，凭 ``mcp.default`` 已有的“会话 → kernel”，只差会话对面是谁（loommux#035：十天里有两台始终认不出）。
MCP 的 ``initialize`` 必报名字与版本，会话号在同一个请求的回应头里，所以门在 ASGI 那一层看这一个请求就接得上两头：请求体一边转交一边
留一份，回应以 200 开始、头里有 ``Mcp-Session-Id`` 时，写下 ``mcp.session.opened``。一个工具都没调过的会话也记得到；FastMCP 的
``on_initialize`` 里的 ``session_id`` 与请求头不是同一个（:ref:`约束 <MCP 那扇门：管自己的 kernel，会话记得默认::约束>`），不从那里取。

同一处还看得见它会不会说新协议：会说 2026-07-28 的先发 ``server/discover``，这扇门不认，它再退回 ``initialize``。前一个请求没有能用的会话
号，单记一条 ``mcp.protocol_tried``，与会话凭 client、version 对。门什么时候换协议（:ref:`边界 <MCP 那扇门：管自己的 kernel，会话记得默认::边界>`），
就数近来开过会话、却没有这样试过的是哪几家。

只记连接的这一件事实，不记进每一条请求：日志仍按 kernel 组织（“考虑过、因何不取”的“记下调用方”）。名字是对面自报的，只用来认人，
不据它行事。

### 两种进程，汇成一条流

* 守护者：``serve`` 配置根 logger，一个终端出口（stderr，人读的那一行），级别由配置的 ``log_level`` 定，默认 ``info``；配置给了
  日志目录时再一个文件出口（JSON 一行，从 INFO 记起，按天滚动，:ref:`日志落盘`），根取两者里低的那一级。
  MCP 库（``mcp`` 这一支 logger）每次调用说一行 INFO，会话与调用 loommux 已经在 ``mcp.session.*``、``*.request`` 里记了，所以
  这一支压到 WARNING，它的警告与错误照收；mcp 1.30.0 正常关会话时以 ERROR 报的那一条 ``ClosedResourceError``（“Error in standalone
  SSE writer”，https://github.com/modelcontextprotocol/python-sdk/issues/3833）什么都没坏，只滤掉这一条。上游不在 1.x 修（2026-12-11
  以 NOT_PLANNED 关闭，2.x 已经不报），门换成 postcard 时删掉过滤器（:ref:`边界 <MCP 那扇门：管自己的 kernel，会话记得默认::边界>`，
  loommux#033）。构造
  ``RuntimeServer`` 以后把 Anycorn 的 ``errorlog`` 换成 ``logging.getLogger("anycorn.error")``，它的话只出一遍。钩子：
  ``threading.excepthook``、``sys.unraisablehook``、事件循环的异常处理器（在 ``anyio.run`` 里面、循环起来以后设），都写成
  ``crash``。后台任务的异常一路冒出 ``anyio.run``、守护进程随之退出时，入口接住它写成 ``crash`` 再退出（Hypermorph 的
  ``daemon/__main__.py`` 也这样）：不然它只是 Python 打在 stderr 上的回溯，进不了以后的文件出口。
* kernel：一个开机扩展（``in_kernel/logs.py``），登记在 ``--ext`` 清单的第一个，接得住后面几个扩展的崩溃。它给 ``loommux``
  这一支 logger 装一个处理器、不往上传：记录写成 JSON 一行，写进守护者给的那根管道；级别随守护者（拉起那一刻根的有效级别）。
  根是使用者的，不碰（约束表）。管道的 fd 号与级别经两个环境变量交给每一生，名字与别的环境变量一起登记在
  ``contract/names.py``；扩展读完就从环境里拿掉，写端设成不可继承：使用者的子进程拿不到这根管道。

  * 写法：一条记录一次完整写入，加锁（超过 ``PIPE_BUF`` 的写入不再是原子的）；写端设成非阻塞，管道满了这一条丢掉、记一个数，
    下一条带上丢了几条：宁可丢记录，不让 kernel 卡在写日志上。读端没了（守护者不在）得到 EPIPE，同样丢掉；这时守夜人正在
    收这一生（:ref:`守护者不在了，这一生自己收掉`）。
  * 线程的钩子接在原来的前面，只收 loommux 自己的线程（名字以 ``loommux`` 开头的，例如记录线程），别的交还原来的钩子：
    使用者自己的线程崩了，回溯照旧进格子的输出，那是格子的内容，不是系统的崩溃。kernel 里的事件循环是 ipykernel 的，
    不另设异常处理器；loommux 在它上面只有一个长住的任务（监视的根任务），它挂一个结束回调，非正常结束写 ``crash``。
  * ipykernel 自己的应用日志（``IPKernelApp``）不往上传，它的处理器直接写原来的 stderr，到守护者的终端；不并进这一条流。

* 汇流：守护者拉起每一生时开一根管道，一条线程（不是事件循环上的任务：事件循环卡住时照样读）一直读：每一行还原成记录
  （``contract/logs.py`` 的 ``record_from_json``，进程名换成 ``kernel <号>``），补上号，照记录上的 logger 名交给守护者的
  日志；带着丢了几条的，先记一条 ``log.dropped``；解不开的一行原样记成 ``log``。读到结尾就停；重启是新的一生，新的一根管道
  （评审实测旧的读到结尾、新的接上，2026-12-02 实现时又在真守护者上看过）。
* 观察者在守护者以外的进程里（别处的 IPython 调 ``loommux``）：它的 ``*.request`` 写在它自己的进程里，那里怎样配置归那个宿主；
  守护者这一侧照样有 ``cell.submitted`` 与 ``cell.finished``。loommux 的 kernel 里的观察者，经上面那根管道汇进来；测试断言
  kernel 一侧的事件时，要等它经管道到达。

### 级别与出口

* INFO：里程碑，与每一次请求的结局。默认就有，终端上看得见，以后的文件里也全在。
* WARNING：出了事，有人接着管：起不来、进程死掉、找不到 cgroup、守夜人没起、历史没记全。
* ERROR：没有调用方的崩溃，带回溯。
* DEBUG：留给以后更细的事件，默认不出。
* 出口两个：终端，从 ``log_level`` 起；文件，``<配置目录>/<log_dir>/daemon.jsonl``，JSON 一行，从 INFO 起，过零点滚动，留
  ``log_keep_days`` 天。存在哪里、留几天、终端从哪一级起，都写在配置目录里（:ref:`配置：往上找最近的 .loommux/`）。复盘直接读 JSON 行。

### 加一条日志

* 先在目录里登记事件：名、级别、一句话、字段与取值；再在事情发生的地方 ``logs.event(…)``；测试用 ``caplog`` 核对它出现、字段对。
* 拒收在接住它的地方记（观察者、门的 ``except``），守卫里不写：守卫每次提交都重新求值。
* 笼统的 ``except Exception`` 要么交回调用方，要么写日志，不悄悄吞掉；ruff 开 ``BLE``（笼统的 ``except``）、``LOG``（logger 的取法）
  与 ``G``（日志的消息不用 f-string 拼），已有的 ``# noqa: BLE001`` 随之生效。


## 边界

* 守护者以外的进程里的观察者，它的请求记录不在守护者的流里。
* 命令行是一次调用一个进程，它自己的诊断（连不上、用法错）写在它自己的 stderr 上；它的请求在守护者这一侧有记录。
* 守夜人收尾时守护者已经不在，它说的话没有出口。
* 写 fd 2 的东西（ipykernel 自己的应用日志、kernel 里子进程的 stderr，以及守护进程卡住时 ``kill -USR1`` 打出的所有线程的栈）
  直接到守护者的终端，不在这一条流里，文件里也没有。栈由 ``faulthandler`` 在 C 层的信号处理里写，事件循环卡住、logging 的锁
  被占着也打得出，所以故意不经 logging。
* kernel 的记录在管道满时会丢，丢了几条随下一条记下。
* 不记内容：复盘要看某一格写了什么，这一生还在就翻历史，不在了就看不到；日志里只有它的大小与格子头。
* 终端出口照实打：一台 kernel 反复死，就反复有那一行，不去重。
* 监视里抛 ``SystemExit`` 会让整台 kernel 进程退出（loommux#018，实现时验证评审的推断发现的）：kernel 里来不及写什么，
  守护者一侧的 ``kernel.died`` 是唯一的一行。


## 考虑过、因何不取

**记下调用方。**初稿为了把调用方写进每一条记录，给命令声明 Hypermorph 的 ``Caller`` 参数、给路由加署名头。不取的是这条路：
日志按调用方组织，又为它改协议。业务的单位是 kernel，描述说这一段工作在做什么，复盘的分组键是这一次守护者、kernel、拉起与票号，用不着
先知道是谁。

不取的不是署名本身。连接上的署名（命令行的 ``--caller``、kernel 里 ``Kernels`` 署的号、页面署的“小亮”）是 Hypermorph
留着的关联位：一个不透明的标签，署的是人、程序还是一次运行都由写它的一方定，与上下文里的 ``DOOR`` 同类，用不着时安静地带着，
要追一段工作时凭它串起散在各处的动作。一个临时的化名在它自己那一段运行里照样是好的关联键，像只活一次的 trace id。它眼下
没有接进记录，是因为还取不到：署名随每条命令到了 Hypermorph 的 Runtime（``Command.caller``），却只填进声明了 ``Caller`` 的命令；
门上的路由与 MCP 用的是守护者里的本地客户端，也不带它。要用的那一天，这一步在 Hypermorph 那一层做（让执行中的命令取得到它，
例如放进上下文），loommux 再像 ``DOOR`` 一样把它并进字段；不在 loommux 里给每条命令加参数。

**kernel 用 ``logging`` 写 stderr，守护者把 kernel 的 stderr 接成管道读。**初稿这样定。评审实测走不通：kernel 里的 ``sys.stderr`` 是
ipykernel 的 ``OutStream``，记录进了格子的输出；改写 fd 2，又被 ipykernel 的 fd 捕获收进格子输出；接 fd 2 当管道，读端没了 kernel 就卡住。

**kernel 写到继承来的终端，守护者不读。**更早的一版：kernel 自报名字，守护者卡住时 kernel 照样说得出话。目的推到落盘复盘以后，
记录要在一处，这条路进不了守护者的出口；而且同样撞上 ``OutStream``。

**kernel 的记录经旁路消息送给守护者。**旁路自己坏了时，没有人报它坏了；专用管道不经过 kernel 的消息系统。

**kernel 里配置根 logger。**初稿写“配置这个进程的 ``logging``”。根是使用者的：根上有了处理器，格子里的 ``logging.basicConfig``
悄悄不生效，使用者自己的 ``logging.info`` 流进守护者的日志，而那是格子的内容。loommux 自己的代码都在 ``loommux`` 下面
取 logger，出口挂在这一支上就全收到了。

**把 kernel 的 fd 2 也读成 ``kernel.stderr`` 事件。**使用者的子进程（测试、训练）的 stderr 也走 fd 2，全会变成日志，与“不记内容”冲突，
还会刷满日志。

**在提交时记闹钟。**守护者只收到交格子那一次的预估，之后 ``wait`` 写的闹钟它不知道；结局与闹钟在观察者的同一行，才数得出“闹钟响得准不准”。

**目录里没有的名字当场报错。**写日志的地方在命令里，抛出会让事务回滚、拒了使用者的格子；改成测试里扫源码核对。

**只在出错时写，使用的经过放 DEBUG、默认关。**复盘要的是比例：拒收占几成、闹钟响得准不准，只记出错的数不出分母；默认关着，
复盘时就什么都没有。

**每次翻历史、每次心跳、每句环境的话都记。**观察者 50 毫秒问一次历史，心跳半分钟一次，体征每格一句：按次数记会刷满日志。

**structlog、loguru。**第二套 API。依赖的库（Hypermorph、jupyter_client、Anycorn）说的都是标准库的 ``logging``，一套就全收进来。

**Rich 的 RichHandler。**好看；可 kernel 那一侧要同一种写法，``contract`` 只用标准库。颜色以后只给级别上色就够。

**一句话的日志，不要事件名。**人读得懂，查询数不了：同一件事换个说法就是两类。

**记源码与输出。**内容在这一生的历史里；落盘的日志活得比历史长，多一份内容，也把日志撑大。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 30 32 38

   * - 这里的
     - 来自
     - 取了什么
   * - 对象是此刻，日志是经过
     - Jay Kreps 的 The Log（2013）与 Martin Kleppmann 的 *Designing Data-Intensive Applications* 第 11 章（Hypermorph 的设计方向已引）
     - 表与日志的分工：活对象交付此刻，经过另成一条日志
   * - 守护者像 ``/proc``，日志是它的 ``dmesg``
     - Linux
     - ``/proc`` 读的那一刻给现在；``dmesg`` 是走到现在的事件
   * - 记录写成往外流的事件，存不存、往哪送由宿主定
     - The Twelve-Factor App 第十一条 Logs（Adam Wiggins，2011）
     - 应用把日志当事件流写出、不管路由与存储；这里写 stderr，因为 stdout 被 ``--announce`` 占了
   * - 每一次请求一行带全部字段的结局
     - Brandur Leach，Canonical Log Lines（Stripe，2019）
     - 一行就能分组计数，不必拼几行日志
   * - 库只取 logger，宿主配置；没有等待者的失败写日志
     - Hypermorph 的惯例与设计方向
     - loommux 站在它上面，同一条规矩
