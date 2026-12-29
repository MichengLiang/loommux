# loommux 规格

loommux 每一处的准确含义：守护者怎样托管，两种活对象的状态与命令，kernel 里的监视与旁路消息，读者怎样翻译
Jupyter 消息，kernel 进程怎样启动与结束，观察者怎样等。为什么是这个样子，见 :ref:`loommux 的设计：为什么是这个形状`。

碰操作系统的几处（这一生的边界、看板的读数、守夜人、kernel 进程怎样拉起与结束）照 Linux 写：Linux 是原文，边界是 systemd 的
scope（一个 cgroup），进程退出由 pidfd 发现。macOS 的译本与 Windows 留的口与它不同在哪里，只在 :ref:`平台：两个方向，各有原文与译本`
写一份；讲到这几处的小节各指一次路。


## 托管

守护者是一个 Hypermorph 的宿主持有的应用：

.. code-block:: python

   loommux.daemon(runtime, request_stop, *, startup=(), recycle_when=None, url=None, mcp=None, board_seconds=2.0, boundary=None)

它在宿主的 Runtime 里打开 ``daemon`` 对象，交出它；退出时收掉它拉起的全部 kernel，连同每一生派生的全部进程，对象随之
结束。应用函数住在 ``loommux/keeper/application.py``，公开的名字是 ``loommux.daemon``。``startup``
是开机文件（``.py`` 或 ``.ipy``）的路径，每个 kernel 开机与重启时依次执行；要绑定它，用
``functools.partial(loommux.daemon, startup=[...])``。
``recycle_when`` 是自动回收的初值：组（``"declared"``、``"undeclared"``）到筛选的映射（见对象 ``daemon`` 的“自动回收”），
每条必须写时间，否则抛 ``TimelessPolicyError``；给没声明的一组写了离开多久抛 ``AwayUndeclaredError``；没写的组不自动收，
None 是全关。同样用 ``partial`` 绑定。
``url`` 是 kernel 连回守护者的地址，宿主开的那扇门：守护者拉起每一生时把它写进那一生的环境（见“kernel 进程”），kernel 里的
``Kernels`` 连它；None（默认）时没有地址，kernel 里用不了 ``Kernels``。同样用 ``partial`` 绑定。
``mcp`` 是挂在门上的 MCP 门（见“MCP 门”），与交给 ``create_app`` 的是同一个对象：守护者打开自己的对象以后进入它的会话管理，
收 kernel 之前退出；None（默认）时没有 MCP 门。同样用 ``partial`` 绑定。
``board_seconds`` 是看板读一轮的间隔（见对象 ``board``）。默认 2 秒是给看的人的节奏；测试等读数时给短的。
``boundary`` 是每一生的边界，名字同配置目录里的 ``boundary``（见“配置目录”）：None（默认）取这个操作系统的第一种，这台机器上不认的名字
抛 ``ValueError``，原因列出认的几种。它成为 ``daemon`` 的 ``boundary``。托管时不核对它开不开得起来：开不起来的，拉起时 kernel 以 ``failed``
结束，原因是那个边界工具的原话（见“kernel 进程”）。
守护者来不及收尾就消失时（被 SIGKILL、宿主不经收束退出），每一生由自己的守夜人收掉（见“kernel 里”的
``loommux.in_kernel.lifeline``）。

在 IPython 里，交给 Workbench 托管，守护者跨格子存活：

.. code-block:: python

   from functools import partial

   from hypermorph import Workbench
   import loommux

   bench = await Workbench.start()
   door = await bench.serve(port=8811, app=loommux.create_app)   # 门：页面、Agent 那扇门、检查器与对象协议
   await bench.enter(partial(loommux.daemon, url=door.address))  # 门的地址交给守护者，kernel 里的 Kernels 连它

门可以开在守护者之前：门上的路由与对象协议在请求到来时才去目录里找对象。不开门时写 ``await bench.enter(loommux.daemon)``，
kernel 里没有地址。

要 MCP 门时，造一个，同一个对象交给门与守护者两边：

.. code-block:: python

   mcp = loommux.McpDoor()
   door = await bench.serve(port=8811, app=partial(loommux.create_app, mcp=mcp))
   await bench.enter(partial(loommux.daemon, url=door.address, mcp=mcp))

作为独立的守护进程：

.. code-block:: console

   loommux serve

``python -m loommux serve`` 是同一个入口（见“命令行”）。值都从配置目录来（下一节），参数只有两个：

``--config DIR``
   用哪个配置目录，不再往上找；相对路径按工作目录解析。不存在或不是目录时，在绑端口之前以 2 退出。
``--announce``
   开始听以后，往标准输出报一行实际地址 ``http://<host>:<port>``，这是标准输出的第一行。托管守护进程的程序用
   ``port = 0`` 的配置目录与 ``--announce`` 起它、读这一行，不去探端口。IPv6 的地址加方括号。

入口先绑好端口、开始听，再把监听套接字交给 ``RuntimeServer``；所以报出这一行时已经连得上。
守护进程把自己的地址交给守护者（``url``），就是 ``--announce`` 报的那一行；监听在通配地址（``0.0.0.0``、``::``）上时，交的是
对应的回环地址（``127.0.0.1``、``[::1]``）：kernel 与守护者总在同一台电脑上。

退出码：

* ``0``：照请求停下了。SIGINT 与 SIGTERM 都是停下的请求，运行中先收掉全部 kernel、再关网络；报出地址以后、开始服务以前收到的，
  由入口接住，同样以 0 退出，不打回溯。
* ``1``：起不来或崩了。端口绑不上时一行 ``听不了 <地址>：<原因>`` 写到 stderr（端口已被占时后面接
  ``（多半是另一台守护进程在听）``），记一条 ``daemon.unbound``（ERROR，字段 ``url``、``reason``），不打回溯；装配或运行中冒出的
  异常记成 ``crash``。
* ``2``：配置不成立（下一节），没有启动，在绑端口之前。
* ``130``：强行打断。收尾途中第二次停下请求是催它快走（不再等 kernel 收完尾，直接收掉，照常收束 Runtime 与网络），仍以 0 退出；第三次
  落回进程默认的处理，收尾没有走完，记一条 ``daemon.forced``（WARNING），以 130 退出，不打回溯，被打断的收尾连带冒出的
  取消不记 ``crash``。第三次是 SIGTERM 时按默认处置被杀。

### 配置目录

``serve`` 用的配置目录：``--config DIR`` 点名的那个；没点名时，从工作目录往上第一个是目录的 ``.loommux``；都没有时不用配置
目录，每项取默认、没有开机文件、日志只写终端。启动时记一条 ``daemon.config``（``directory``：目录的路径或 None；``how``：
``named``、``found`` 或 ``none``；``boundary``：每一生的边界，没写时取的默认也写出名字）。目录里读两样，在启动时读一次（``loommux/contract/config.py``）；开机文件交给每一生的是路径，
文件的内容由那一生的 IPython 在开机时读：

* ``config.py``：执行一次，模块级的名字里，以 ``_`` 开头的、模块、类与函数（``inspect.isroutine``）不读，其余每个都要是下表
  的一项，值要合它的校验；执行时抛错、有不认识的名字、值不对，``serve`` 不启动：原因（文件、名字、为什么）一行写到 stderr，
  前面是“配置不成立，守护进程不启动：”，以 2 退出，在绑端口之前。``recycle_when`` 的每条筛选再照 ``Daemon`` 的策略校验（形状
  与 ``set_recycle_when`` 的相同，必须有时间）。

  .. list-table::
     :header-rows: 1
     :widths: 18 18 64

     * - 名字
       - 默认
       - 含义与校验
     * - ``host``
       - ``"127.0.0.1"``
       - 监听的地址，不空的文字；IPv6 也可以（例如 ``"::1"``，页面的浏览器冒烟就绑它：WSL 对没人听的 ``::1`` 当场拒绝）
     * - ``port``
       - ``8811``
       - 端口，0 到 65535 的整数（``bool`` 不算）；``0`` 由系统挑一个空着的
     * - ``boundary``
       - ``None``
       - 每一生的边界，``None`` 或不空的文字：``None`` 取这个操作系统的第一种（原文；Linux 上是 ``"systemd_scope"``）。Linux 上认
         ``"systemd_scope"`` 与 ``"process_tree"``，macOS 上只认 ``"process_tree"``，Windows 上只认 ``"job_object"``；别的名字同样是配置不成立，
         原因列出这台机器上认的几种
     * - ``recycle_when``
       - ``{}``
       - 自动回收的初值：组（``"declared"``、``"undeclared"``）到一条筛选（``Filter``）；没写的组不自动收。运行中用 ``daemon``
         的 ``set_recycle_when`` 改，不写回文件
     * - ``log_level``
       - ``"info"``
       - 终端出口的级别：``debug``、``info``、``warning``、``error``
     * - ``log_dir``
       - ``"logs"``
       - 日志文件的目录，相对路径按配置目录解析；``None`` 不落盘。文件是 ``<log_dir>/daemon.jsonl``
     * - ``log_keep_days``
       - ``30``
       - 今天这一份之外再留几份旧的日志文件（``backupCount``），至少 1

  名字与值都对以后、绑端口之前，``serve`` 再核对两样（:ref:`用哪一种边界：部署的人说，serve 核对`）：

  #. 设施的下限（平台的 ``unmet``）：Linux 上对自己的进程号调一次 ``os.pidfd_open``，经它调一次 ``signal.pidfd_send_signal``（信号 0），再关掉。
     ``os`` 里没有它时一行写到 stderr：
     ``守护进程起不来：解释器 <sys.executable> 没有 os.pidfd_open（它的构建没带上）；换一个带它的解释器，例如 uv python install 3.13 装最新的补丁版``；
     ``os.pidfd_open`` 抛 ``OSError`` 时：``守护进程起不来：这台机器上调不通 os.pidfd_open：<strerror>；内核要 5.3 以上，沙箱的 seccomp 要放行 pidfd_open``；
     ``signal.pidfd_send_signal`` 抛 ``OSError`` 时：``守护进程起不来：这台机器上调不通 signal.pidfd_send_signal：<strerror>；沙箱的 seccomp 要放行 pidfd_send_signal``。
     都以 1 退出。
  #. 所选边界的前提（那一种的 ``unstarted_reason``）：``systemd_scope`` 用 kernel 拉起时同样的参数跑一次 ``systemd-run … true``（至多等 30 秒；
     找不到 ``systemd-run`` 时原话是“这台机器上没有 systemd-run”，等满时是“systemd-run 等了 30 秒还没开出 scope”），``process_tree`` 与
     ``job_object`` 没有要核对的。不成立时写到 stderr：``配置不成立，守护进程不启动：边界 systemd_scope（没写 boundary，取默认）
     开不起来：systemd-run 开不了 scope：<它的原话>``，下一行列出这台机器上还认的几种与改法（``在 config.py 里写 boundary = "process_tree"``），
     以 2 退出。写了 ``boundary`` 时括号里是“写在 <config.py 的路径>”；没有配置目录时，改法是“loommux init 建一个 .loommux/，在它的 config.py 里写 boundary = …”。

* ``startup/``：名字以 ``.py``、``.ipy`` 结尾、不以 ``.`` 开头的文件，按名字排序，就是开机文件（``daemon`` 的 ``startup``）。

日志的文件出口（有配置目录、``log_dir`` 不是 None 时）：``logging.handlers.TimedRotatingFileHandler``，``when="midnight"``，
``backupCount=log_keep_days``，UTF-8；记录照 ``JsonFormatter`` 写成 JSON 一行，级别 INFO；过零点滚成 ``daemon.jsonl.YYYY-MM-DD``。
根 logger 的级别取终端与文件里低的那一个，kernel 里的级别随它（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。目录不存在时建出。

``loommux.init(directory=".")``，命令行 ``loommux init [DIR]``：在 ``directory`` 里建 ``.loommux/``（``directory`` 不存在时
一并建出）、它下面的 ``startup/``；写 ``config.py``（``loommux.contract.config.render()``：模块说明，每一项设置一段，意思一行、
注释掉的 ``名字 = 默认值`` 一行，有例子的再接意思与注释掉的赋值各一行；字符串写成双引号）与 ``.gitignore``（``logs/``、
``__pycache__/``）。已经在的文件不覆盖。交回每个文件一行：``新建 <路径>`` 或 ``原来就在 <路径>``，最后一行是开机文件的目录。

进程入口用 Hypermorph 的 ``RuntimeServer``，跑在 asyncio 上（jupyter_client 的异步接口要求 asyncio），地址上装的是
``create_app`` 的全部，连同 ``/mcp/`` 上的 MCP 门（下文“门”“MCP 门”）；Ctrl+C 或 SIGTERM 先结束 MCP 的会话、收掉全部
kernel，再关网络。另一个 Python 程序用 ``Workbench.connect(地址)``
（跨格子）或 ``PythonClient.remote(地址)`` 连进来，句柄的用法与本地相同。

守护者的宿主必须跑 asyncio 事件循环。Workbench 的宿主线程是 asyncio；自己写宿主时（例如测试里的 ``anyio.run``），
用 asyncio 后端。


### 电脑睡着的时间

守护者每秒把墙上的钟与单调钟（``time.monotonic()``）对一次。自上一次以来，墙上的比单调的多走了 5 秒以上，就记下一觉：从上一次对钟的时刻，到这一次的时刻，睡了多走的
那么多秒。少于 5 秒的、墙上的钟往回走的，都不记，也不攒到下一次。睡着指什么、为什么这样认，见 :ref:`时刻用墙上的钟，时长不算睡着的那一段`。

* 开始早于一觉的正中间、结束晚于它的格子、一眼与监视，跨过了这一觉；``asleep`` 是跨过的每一觉的秒数之和。算 ``asleep`` 以前先对一次钟。还没结束的算到此刻：
  记下一觉以后，守护者让每台 kernel 把还在跑的几样改一遍。
* 干活的时间是 ``finished``（还在跑的是此刻）减 ``started`` 再减 ``asleep``，不到 0 算 0；醒来那一页、页面与日志的 ``seconds`` 都是它。
* 监视登记时说已经跑了几秒（``elapsed``）的，``started`` 从登记的时刻往前推那么多秒，推过一觉时再往前推那一觉的长度。
* 日志：每一觉记一条 ``host.slept``，``started`` 是睡着以前最后一次对钟的时刻，``asleep`` 是睡了多少秒，不带是哪台 kernel。``cell.finished``、``look.finished``、
  ``watch.finished`` 带 ``started``、``seconds``、``asleep``：没睡过的 ``asleep`` 为 None，没开始就结束的三样都是 None。``cell.request``、``look.request``、
  ``wait.request`` 同样带这三样，说的是等的人停在那里的那一段，由观察者在开始与结束时各读一次两只钟算出，两次之间多走的合起来满 5 秒才算睡着；门上先拒的没有这三样。``started`` 写成本地时区、到毫秒的 ISO 8601。

## 对象 ``daemon``

身份固定为 ``daemon``。

.. list-table:: 状态
   :header-rows: 1
   :widths: 20 20 60

   * - 字段
     - 类型
     - 含义
   * - ``python``
     - ``str``
     - 启动 kernel 的解释器，就是守护者自己的 ``sys.executable``
   * - ``boundary``
     - ``str``
     - 每一生的边界：``systemd_scope``、``process_tree`` 或 ``job_object``，托管时给的 ``boundary``，没给时这个操作系统的第一种。标题“边界”
   * - ``code``
     - ``str``
     - 每一生从哪一份 ``loommux`` 起，给人看的一句：版本；盘上的包有 git 跟踪时再加最近一次动到它的提交，与有没有没提交的改动，例如
       ``0.13.1 · 2e3d90e，有没提交的改动``。``refresh_code`` 换过以后，接着说最近一次换的时刻与 ``in_kernel`` 的提交：
       ``0.13.1 · 2e3d90e；in_kernel 换于 12-23 01:20:05 · ab12cd3``。标题“代码”
   * - ``startup``
     - ``list[str]``
     - 开机文件的绝对路径，按执行顺序
   * - ``recycle_when``
     - ``dict[Group, Filter]``
     - 自动回收：每组至多一条存下来的筛选，那一组里合它的 kernel 由守护者收掉；没写的那一组不自动收，空的是全关
       （默认）。标题“自动回收”
   * - ``url``
     - ``str | None``
     - kernel 连回守护者的地址，托管时给的 ``url``（见“托管”）；拉起每一生时写进它的环境。None 时 kernel 里用不了
       ``Kernels``。标题“地址”

``create(description: str, cwd: str | None = None, parent: str | None = None) -> str``
   申请一个 kernel，交回守护者发给它的号：当场在 Runtime 里打开 kernel 对象，状态 ``starting``，再由监督拉起进程。
   顶层的号按申请的先后是 ``1``、``2``、``3``……；给了 ``parent`` 时号在 ``parent`` 名下另起，``7`` 的孩子是 ``7/1``、``7/2``……，
   它放进 ``parent`` 那个 kernel 的组（见“一组 kernel”）。回收了的号不再发；发了号而那次事务没有提交，号也不再发：号唯一、
   递增，不保证连续。号只在这个守护者里唯一，守护者再起来从 ``1`` 数。
   ``description`` 是这台 kernel 在做什么：一行，不全是空白（``^[^\r\n]*\S[^\r\n]*$``），可以与别的 kernel 相同，不参与寻址；
   它成为 kernel 对象的 ``description``。
   ``cwd`` 是 kernel 的工作目录，省略时取守护者此刻的工作目录；开头的 ``~`` 是家目录，相对路径按守护者的工作目录解析。它成为 kernel 对象的
   ``start_dir`` 与最初的 ``cwd``。
   三个参数的标题是“描述”“工作目录”与“放进哪一组”。

   * ``parent`` 写的不是号（``daemon``、``board``、``presence`` 也不是）时抛 ``NoParentError``，说出号怎样写：
     ``'build' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2``；不是此刻打开着的 kernel 时同样抛：
     ``没有号为 9 的 kernel，放不进它的组``；它正在回收时同样抛，``7 正在回收，放不进它的组``。被拒的申请不占号。
   * ``cwd`` 不存在或不是目录时抛 ``NoDirectoryError``：``工作目录 /x 不存在``、``工作目录 /x 不是目录``，同样不占号。工作目录定了就改不了，
     等进程起不来再说，申请出来的这一台只能回收。
   * 守护者正在退出时抛 ``KeeperLeavingError``：``守护者正在退出，不再开新的 kernel``，不占号。
   * 描述不合（空的、全是空白、有换行）时 Runtime 照声明拒收（``PublicValueError``），也不占号。
   * 进程起不来（工作目录进不去、解释器缺依赖……）不在这里报错：kernel 对象变成 ``failed``，原因写在它的
     ``error`` 里。

``refresh_code() -> str``
   以后拉起与重启的 kernel 用盘上此刻的 ``in_kernel``，交回此后的 ``code``；正在跑的不动。盘上指守护者自己导入的那个 ``loommux`` 包所在的目录。它是协程，做完才交回，
   这期间 ``daemon`` 的别的命令等着。

   * ``contract`` 与 ``platforms`` 里 ``keeper.py`` 以外的 ``.py``，去掉文档字符串与注释，与守护者启动时的不同（多了、少了也算），或
     ``__init__.pyi`` 里取自 ``in_kernel`` 的名字不同：抛 ``KeeperOutdatedError``，例如
     ``contract/names.py 与守护者启动时的不同：这是守护者与 kernel 照同一份说话的约定，只换 kernel 这一边就对不上，要重启守护者``。
   * ``in_kernel`` 的 ``.py`` 与正用着的一字不差：不换，交回原来的 ``code``。
   * 拼好新的一份（``<守护者的临时目录>/code/<递增的号>/loommux``：``in_kernel`` 是此刻的，其余是守护者启动时的），试开一台，不执行开机文件。扩展有一样加载不成、
     或 10 秒（``TRIAL_SECONDS``）里没有就绪：抛 ``BrokenCodeError``，带上它在标准错误里说的最后一行，例如
     ``用盘上此刻的 in_kernel 试开一台，没有起来，没有换：ImportError: …``，没有就绪的先说等了几秒；新的那一份删掉，原来的照常用。核对时遇上不成语法的文件也抛它，说是哪个文件第几行。
   * 换过的几份都留到守护者退出：正在跑的还会从自己那一份晚导入。

### 一组 kernel

* 号就是组：``7/1`` 在 ``7`` 的组里，``7/1/1`` 在 ``7/1`` 的组里。不另记 ``parent`` 字段。访问一律用完整的
  号：句柄（``client.get("7/1")``）、命令行（``kernel 7/1 interrupt``）、路由（``POST /kernels/7/1/cell``）。
* 父 kernel 就是号去掉最后一节。它一开始回收（``stopping``），守护者随即对它的孩子无条件 ``recycle()``，不等它走完，一层层收下去；守卫拒收（已经在回收）
  就放下。守护者每读到一份目录，还对其中父 kernel 的号已经不在目录里的子 kernel 做同一件事：父亲开始回收的那一刻，孩子的申请可能还没提交。号不再发给别人，
  目录里有那个号，就是它的那一个父亲。
* 只在父 kernel 回收时连带：它重启、进程自己退出（``dead``）、没能启动（``failed``）时，孩子照常。
* 连带回收不经过筛选与 ``seen``：父 kernel 走了，它的组随之结束。

``set_recycle_when(group: Group, condition: Filter | None = None) -> None``
   设定自动回收：把 ``recycle_when`` 里 ``group`` 那一条换成 ``condition``；不给就是关掉这一组的，另一组不变。按钮上的字是
   “设定自动回收”，参数的标题是“哪一组”与“筛选”。立即生效：回收器照新的筛选重算。

   * ``condition`` 的 ``idle_minutes`` 与 ``away_minutes`` 都为 None 时抛 ``TimelessPolicyError``（``ValueError`` 的子类，
     公开的错误），``recycle_when`` 不变：没有时间的筛选，每个 kernel 一申请就合上，存下来就是一开就收。
   * ``group`` 是 ``undeclared`` 而写了 ``away_minutes`` 时抛 ``AwayUndeclaredError``（同上），``recycle_when`` 不变。

### 筛选

``Filter``（``loommux/keeper/housekeeping/selection.py``）是一个值，三个字段都要写（不按的时间写 None），人在页面上挑与守护者自动回收用的是同一种。筛选总是对一组说的
（``Group``）：``declared`` 是有人声明过在场的一家，``undeclared`` 是没有的（见对象 ``presence``）；一行在哪一组，看它那一行的
``last_seen`` 是不是 None。

* ``idle_minutes``（标题“最后操作超过（分钟）”）：``int``（1 到 525,600，也就是一年）或 None。一行的 ``touched`` 不晚于此刻减去这么多分钟
  才合；None 是不按时间筛。
* ``away_minutes``（标题“离开超过（分钟）”）：``int``（范围同上）或 None。一行所在的那一家此刻没人
  按住（``attendees`` 为 0）、且 ``last_seen`` 不晚于此刻减去这么多分钟才合；None 是不按它筛。只对 ``declared`` 一组：对
  ``undeclared`` 写了它，``select`` 与 ``set_recycle_when`` 抛 ``AwayUndeclaredError``。
* ``running``（标题“在跑的”）：``exclude``（不选在跑的）、``include``（也选）、``only``（只选在跑的）。“在跑”是看板那一行的
  ``running``。

一行合不合按它的子树判（它自己，与身份以 ``它/`` 开头的各行，见“一组 kernel”）：时间看子树里最晚的 ``touched``，在跑看子树
里有没有一行 ``running``；没有孩子的 kernel，子树就是它自己。在场按一家（身份的第一节相同的那些），看板的行上带的已经是这一家
的数。两项时间都写是“且”。交出的 ``touched`` 是这一行自己的，回收时以它作 ``seen``：在场只是给管理员的信号，``seen`` 不核它。

状态为 ``stopping`` 的行不论筛选怎样写都不合：它已经在回收。判断一行合不合只写在 ``keeper/housekeeping/selection.py`` 一处，看板的 ``select``、
页面与回收器都用它；此刻取墙上时间，与 ``touched`` 同一个钟。

### 自动回收

回收器是守护者里的一位普通客户端（``loommux/keeper/housekeeping/recycling.py``），与人在页面上做的一样，用 kernel 对象的
``recycle(seen=)`` 收：

* ``recycle_when`` 里每一组的那一条，这一组里合它的 kernel 就收（见“筛选”）。``dead`` 与 ``failed`` 照同一条算。
* 合上时调 ``recycle(seen=那一行的 touched)``；被拒（``OperatedSinceError``，或守卫的 ``已经在回收``）就放下。
* 它看看板的投影（每一行的 ``touched``、``running``、``status``、``attendees`` 与 ``last_seen``）与 ``daemon`` 的
  ``recycle_when``，睡到下一行因为时间合上的那一刻（只有时间会让一行自己从不合变成合；两项时间都写时取晚的那一刻；这一家
  有人按住时时间不会让它合上）；投影或策略变化时重算。读数变化不惊动它，它也不轮询。
* 时间是墙上时间（与 ``touched`` 同一个钟）：电脑睡眠以后醒来，超过时限的在那一刻被收。


## kernel 对象

身份就是守护者发给它的号（见 ``daemon`` 的 ``create``）。全部 kernel 就是 Runtime 目录里除 ``daemon``、``board`` 与 ``presence`` 以外的对象。
号写成十进制的数用 ``/`` 连起来（``[1-9][0-9]*`` 一节，组里的一节节接上）；格子头、门的路由、MCP 的工具与命令行在入口照这个写法核对，
写的不是号时说 ``'<写的>' 不是 kernel 的号：kernel 用号寻址，写 7，组里的写 7/2``，不去目录里找。

### 状态

.. list-table::
   :header-rows: 1
   :widths: 16 22 62

   * - 字段
     - 类型
     - 含义
   * - ``description``
     - ``str``
     - 这台 kernel 在做什么：申请时写下，一行；之后由 ``set_description`` 改。可以与别的 kernel 相同，不参与寻址。不写进环境
   * - ``status``
     - 见下表
     - 进程的此刻
   * - ``cwd``
     - ``str``
     - 此刻的工作目录（绝对路径）：``%cd``、``os.chdir`` 都改它。读的是 ``/proc/<进程号>/cwd``：这一生就绪时监督读一次，
       每一格、每一眼与每个监视结束时读者读一次（见“读者的翻译”），变了才改；就绪时读不到取 ``start_dir``，结束时读不到
       不改。目录被删掉时照 ``/proc`` 原样带着 `` (deleted)``
   * - ``start_dir``
     - ``str``
     - 申请时定下的工作目录（绝对路径），每一生从这里开始，重启回到这里
   * - ``pid``
     - ``int | None``
     - kernel 进程号；进程不在时为 None。重启中仍是旧一生的，新一生就绪时换成新的
   * - ``python``、``ipython``
     - ``str | None``
     - 这一生的 Python 与 IPython 版本（``"3.13.16"``、``"9.19.1"``），就绪时取自这一生在 control 通道上答的 ``kernel_info``
       （``language_info.version``、``implementation_version``）；与 ``pid`` 同一条，重启中仍是旧一生的；还没有一生就绪过时为 None
   * - ``launch``
     - ``int``
     - 第几次拉起：申请时为 1，每次 ``restart`` 加一。重启不归零的票号与它无关
   * - ``touched``
     - ``datetime``
     - 最后操作：带时区的墙上时间。对象打开时写下，此后每次 ``submit``、``look``、``interrupt``、``restart``、
       ``recycle`` 写成此刻；观察、``history``、看板的读数与 kernel 自己的动静（输出、格子跑完、监视结束）不改它
   * - ``cell``
     - ``Cell | None``
     - 这一生的最近一格；这一生还没交过格子时为 None（重启完成时清空）
   * - ``output``
     - ``list[str | Display]``
     - 最近一格的输出，一串分段，按到达顺序，整段（见下）；新一格交进来时与重启完成时清空
   * - ``glance``
     - ``Cell | None``
     - 这一生的最近一眼（见“命令”的 ``look``）；这一生还没看过时为 None（重启完成时清空）
   * - ``glance_output``
     - ``list[str | Display]``
     - 最近一眼的输出，同 ``output`` 的规矩；新一眼交进来时与重启完成时清空
   * - ``watches``
     - ``dict[str, Watch]``
     - 各个监视，按名字。结束的归它结束时正在跑的那一格，没有格子在跑时结束的（重启时记为丢了的也是）归下一格；那一格
       过去、新一格交进来时退场。结局（``ok``、``error``）还没 ``delivered`` 的不退场，归新交进来的这一格，直到哪一页把它送到
   * - ``notices``
     - ``list[Word]``
     - 环境说的话（见"kernel 里"），一句一条，按到达的顺序；一个说话者在这一格越过上界时，它说的话换成一条报告（见
       “环境的话的上界”）。归最近一格：它跑着时说的，加上交它时从 ``mailbox`` 送来的；新一格交进来时换成信箱里的
   * - ``mailbox``
     - ``list[Word]``
     - 信箱：没有格子在跑时环境说的话，规矩同 ``notices``，另记一本上界的账。不归上一格；新一格交进来时整批
       成为它的 ``notices``，信箱清空，送过去的算进那一格的上界；重启完成时留着，交给新一生的第一格
   * - ``heard``
     - ``int``
     - 环境的话读到第几句：``notices`` 与 ``mailbox`` 里 ``number`` 不大于它的，都已经画在哪一页上，由画页面的一方报（``delivered``、``left``）。从 0 起，
       只升不降，重启不归零；不超过说过的最后一句
   * - ``error``
     - ``str | None``
     - 进程为什么起不来或为什么不在了

每个字段在声明处带标题（检查器的表头、``help()`` 与远程客户端的描述写的就是它）：描述、状态、工作目录、起始目录、进程号、Python、
IPython、最近一格、第几次拉起、最后操作、输出、最近一眼、这一眼的输出、监视、环境的话、信箱、读到第几句、进程的问题。``watches`` 的键的标题是“名字”。
``Word`` 的 ``text`` 是可以分行的文字（``Multiline``）；``output``、``glance_output`` 与 ``Watch`` 的 ``output`` 里字那一支标了文法 ``ansi``
（终端输出，带着程序自己的颜色；检查器画不出字与图的并集，这三个字段在检查器里是原始的 JSON）；``Cell`` 的 ``source`` 标了文法 ``python``。

``Cell`` 的字段：``ticket``（``"cell-3"``，同一个 kernel 对象里从 1 起递增，重启不归零）、``number``（格子号，
即 ``In[n]`` 的 n：IPython 在这一生里数的，开始执行时由读者照 ``execute_input`` 记下；还没开始执行、没有执行过时为
None）、``source``、``status``、``error``（``"ZeroDivisionError: division by zero"`` 这样的一行，没有错误时为 None）、
``full_output``（交的时候说了要一次读完：醒来那一页整段交付它的输出，不受上界，见“醒来那一页”）。
``started``、``finished``（kernel 开始执行与结束这一格的时刻，取自那几条消息头里的 ``date``，带时区；还没开始、还没
结束时为 None，没有执行就结束的 ``aborted`` 只有 ``finished``，``lost`` 的 ``finished`` 是守护者记下它丢了的那一刻）。
``asleep``（从开始到结束、还在跑的到此刻，中间电脑睡着的秒数，见“电脑睡着的时间”；没睡过、没开始的是 0）。
``owed``（欠着一页：等它的人在它跑完以前先走了，跑完的那一页还没有画过，见 ``left``）。
``moved``（它等着的事最近一次动了的时刻，取自那条消息头里的 ``date``，见“动静”；没有时为 None）。
标题依次是票号、格子号、代码、状态、错误、完整输出、开始、结束、睡着的秒数、欠着一页、最近一次动静。
最近一眼也是一个 ``Cell``：票号是 ``"look-2"``，另起一个序列，同样从 1 起递增、重启不归零；它不进历史，``number``
总是 None，``owed`` 总是 False；状态的取值与格子相同。
格子的 ``status``（取值的标题在括号里）：``queued``（排队；已接受，kernel 还没开始执行）、``running``（执行中）、
``ok``（成功）、``error``（出错）、``aborted``（中止；kernel 的回执说它没有执行这一格，即 Jupyter 的 ``aborted``）、
``lost``（丢失；进程重启或退出时还没结束）。分号后面是取值的解释，检查器悬停时显示。

``Word`` 的字段：``number``（第几句：这个 kernel 对象数的，后说的总比先说的大，重启不归零，中间可以跳号）、``text``、``wakes``（没读过时叫不叫醒正等着
这台 kernel 的人）。标题依次是第几句、话、叫醒。没读过的是 ``number`` 大于 ``heard`` 的；没读过又 ``wakes`` 的，让等着这台 kernel 的 ``cell``、``wait``
先回来（见“观察者的等”）。

``Watch`` 的字段：``status``、``output``（它打印、展示与返回的内容，一串分段，同 ``output``，整段）、``error``、``ticket``（登记它的那一格的
票号；开机文件里登记的、认不出的为 None）、``full_output``（登记时说了要一次读完）、``started``（登记那条旁路消息头里的 ``date`` 减去它带的
``elapsed``，推过一觉时连那一觉也减去）、``finished``（结束那条的 ``date``；``lost`` 时同上）、``asleep``（同 ``Cell`` 的）、``kind``（``plain`` 普通：此刻就等；``appointment`` 带约定：此刻不等；
``service`` 服务）、``remind``（约好的时刻：带约定的是登记或改约那条旁路消息的 ``date`` 加上秒数，普通的是登记它的那一格结束的
时刻，服务与开机文件里登记的普通监视为 None）、``belongs``（结局归哪一格：结束时正在跑的那一格的票号；没有格子在跑时结束的
先为 None，下一格交进来时写成它的票号；还没送到的，每交进来一格写成那一格的）、``delivered``（它的结局已经画在某一页上，见 ``delivered``）、``reminded_by``（最近一次
改约它的那一格的票号；一眼里改的、没改过的为 None）、``cancelling``（有人请求取消它、取消还没落地）、``moved``（同 ``Cell`` 的），标题依次是
状态、输出、错误、登记它的格子、完整输出、开始、结束、睡着的秒数、等不等、约好的时刻、结局归哪一格、结局已送到、改约它的格子、已请求取消、最近一次动静。

输出不裁：``output``、``glance_output`` 与 ``Watch`` 的 ``output`` 都是 ``Annotated[list[Annotated[str, UpdateMode("append"),
Language("ansi")] | Display], UpdateMode("append")]``（``keeper/kernel_object/state.py`` 的 ``Output``，监视的嵌在 ``watches`` 里）：末段是字、
来的也是字时接在末段上，观察者收到一条只带新长出那一截的 ``append /output/<k>``；来的是图、或末段是图时新起一段，观察者
收到 ``append /output``。一格或一个监视没结束，它的输出都在状态里，多长都不裁（:ref:`kernel 对象只放此刻`）。
监视的 ``status``：``running``（运行中；在 kernel 的事件循环上跑）、``ok``（成功）、``error``（出错）、
``cancelled``（已取消；被 ``cancel()`` 取消）、``lost``（丢失；进程重启或退出时还在运行）。

``output`` 是一串分段（``loommux/contract/segments.py``，:ref:`存：一串分段`）：

* 字（``str``）：这一格的标准输出与标准错误、不带位图的表达式结果与展示内容的 ``text/plain`` 加一个换行（没有
  ``text/plain`` 的不留字）、出错时的回溯，都原样，带着程序写下的 ANSI 转义码（上不上色由程序自己决定：IPython 的
  回溯默认带颜色；``!cmd`` 跑在 pty 里，程序看见终端自己上色；经管道起的子进程不上色，pytest 要 ``--color=yes``）。连续的字在
  同一段里，一串里没有两段相邻的字，也没有空字。
* 图（``Display``，只有一项 ``data``）：带着位图（``image/png``、``image/jpeg``、``image/webp``、``image/gif`` 至少一种）的
  结果或展示，``data`` 是它交来的整个 bundle（MIME 类型到内容，位图是 base64），一个展示一段；展示的 metadata 不留。

终端的原文（``as_text``，见“观察者的等”）是这一串把每张图换成它的 ``text/plain`` 加一个换行（没有时写 ``<第一种位图的 MIME>``
加一个换行）以后接起来的字。
归属看父消息号：格子起的 asyncio 任务带着这一格的上下文，它在这一格结束以后才打印的内容仍归这一格。后台线程没有
自己的父消息上下文，ipykernel 把它的打印归到最近一次请求：之后没有新请求时归这一格，之后交了一格或看了一眼，就归
那一格或那一眼（https://github.com/ipython/ipykernel/issues/1603）。线程要让输出留在起它的那一格，就在线程里先调 ``get_ipython().set_thread_parent(parent)``，
``parent`` 是在那一格里用 ``get_ipython().get_parent()`` 取到的。槽位被覆盖以后才到、仍归这一格的内容，不再进槽位，
进这一生的历史（见“历史”）。

### 进程状态

.. list-table::
   :header-rows: 1
   :widths: 16 14 42 28

   * - ``status``
     - 标题
     - 含义
     - 可以按的命令
   * - ``starting``
     - 启动中
     - 进程正在拉起
     - ``recycle``
   * - ``idle``
     - 空闲
     - 可以交格子；监视可能在后台跑
     - ``submit``、``look``、``history``、``restart``、``recycle``
   * - ``busy``
     - 执行中
     - 正在执行一格：从 ``submit`` 被接受起，到这一格结束
     - ``interrupt``（格子 ``running`` 以后）、``look``、``history``、``restart``、``recycle``
   * - ``restarting``
     - 重启中
     - 正在重启
     - ``recycle``
   * - ``stopping``
     - 回收中
     - 正在回收；完成后对象离开目录
     - 无
   * - ``dead``
     - 进程已退出
     - 进程自己退出了：崩溃、被杀或 os._exit
     - ``history``、``restart``、``recycle``
   * - ``failed``
     - 没能启动
     - 进程没能启动，原因在“进程的问题”
     - ``restart``、``recycle``

“含义”一列就是取值的解释，检查器悬停时显示。

状态怎样变：

* 拉起成功 ``starting → idle``；失败 ``→ failed``，``error`` 说明失败阶段、本步耗时与原因。排除故障后可对同一台 ``restart``。
  各步用时和清理前的进程状态见 :ref:`没能启动时只报一次`。
* ``submit`` 使 ``idle → busy``；这一格结束（不论成败）使 ``busy → idle``。
* ``restart`` 使状态变成 ``restarting``、``launch`` 加一，还没结束的格子、没看完的一眼与 ``running`` 的监视当场记为
  ``lost``（与 ``recycle`` 同一个道理）；旧一生道别以后（见“kernel 进程”），派生的全部进程随之收掉，历史随之删掉。重启完成 ``→ idle``，
  最近一格、最近一眼、它们的输出与环境的话清空：新的一生还没交过格子；信箱留着，交给新一生的第一格；监视按名字
  留着，过了新一生的第一格才退场。重启时进程起不来 ``→ failed``。
* 进程自己退出 ``→ dead``，还没结束的格子、没看完的一眼与 ``running`` 的监视记为 ``lost``，``error`` 写明退出码。
  这一生派生的进程不收，留到 ``restart`` 或 ``recycle``。
* ``look`` 不改 ``status``：一眼走子壳，与前台这一格无关。
* ``recycle`` 使状态变成 ``stopping``，还没结束的格子、没看完的一眼与 ``running`` 的监视当场记为 ``lost``：回收是使用者
  结束这一生的决定，没跑完的就随它没了；道别、进程停下、这一生派生的全部进程收掉以后对象结束，它的观察者读到最终状态后
  正常结束。
* 进程就绪、没能启动、进程自己退出这几条结论，以及读者交来的事件，都带着它属于第几次拉起；与此刻的 ``launch``
  不符的放下。

### 命令

命令都立即返回。此刻按不了的由守卫拒绝，客户端收到 ``CommandUnavailableError``，消息里是下表的原因。
命令 docstring 的第一句是按钮上的字：交一格、看一眼、翻这一生的历史、中断正在执行的格子、寄一封信、改这台 kernel 的描述、重启 kernel、回收 kernel。

.. list-table::
   :header-rows: 1
   :widths: 30 34 36

   * - 命令
     - 做什么
     - 守卫的原因
   * - ``submit(source: str, full_output: bool = False) -> str``
     - 交一格：读格子头（见“格子头”），发一张票号，``cell`` 换成这一格（``queued``；参数或格子头说了要全文时 ``full_output`` 为 True），清空 ``output``，``notices`` 换成 ``mailbox`` 里的、``mailbox`` 清空，上一格那里没读过的话照“醒来那一页”的规矩接在最前面，状态变 ``busy``；交回票号
     - ``kernel 还在启动``；``In [3] 还没跑完，跑完才能交下一格：用 wait 等它，或用 look 看一眼``（交进去、正占着主壳的那一格写 ``In [3]``，与“醒来那一页”上它那一段的标题 ``Out[3]`` 同号；还没有格子号时写票号）；``kernel 正在重启``；``kernel 正在回收``；``kernel 的进程已经退出：restart 或 recycle``；``kernel 没能启动：restart 或 recycle``
   * - ``look(source: str, full_output: bool = False) -> str``
     - 看一眼：读格子头，发一张票号，``glance`` 换成这一眼（``queued``，``full_output`` 同 ``submit``），清空 ``glance_output``；交回票号。监督把它发进这一生的子壳，以 ``store_history=False`` 执行：不进 ``In``，不推进执行计数，``_`` 不变，最后一行的值照常显示。前台忙着照样能看；中断打不断它
     - ``kernel 还在启动``；``正在看 look-2，等它看完再看``；``kernel 正在重启``；``kernel 正在回收``；``kernel 的进程已经退出：restart 或 recycle``；``kernel 没能启动：restart 或 recycle``
   * - ``history(first: int = 1, last: int | None = None, *, ticket: str | None = None) -> list[Entry]``
     - 翻这一生的历史（见“历史”）。只读，不改状态；结果只交给调用的一方
     - ``kernel 还在启动``；``kernel 正在重启``；``kernel 正在回收``；``kernel 没能启动：restart 或 recycle``
   * - ``contents(first: int = 1, last: int | None = None) -> list[Line]``
     - 列出这一生的格子（见“历史”）。只读，不改状态
     - 同 ``history``
   * - ``delivered(names: list[str], cell: str | None = None, heard: int = 0) -> None``
     - 这几个监视的结局已经画在一页上：已经结束的写下 ``delivered``，还在跑的与没有的名字不理。给了 ``cell``（票号）时，这一格跑完的样子
       也画过了，``owed`` 写回 False；它已经不是最近一格时不理。``heard`` 是那一页画到第几句环境的话，比已经记着的大时写下。``cell`` 与 ``wait``
       画完一页时调用（见“醒来那一页”）
     - （无）
   * - ``left(ticket: str, heard: int) -> None``
     - 等这一格的人在它跑完以前先走了：它的 ``owed`` 写成 True，已经不是最近一格时不理；``heard`` 同 ``delivered``。``cell`` 与
       ``wait`` 画了它还在跑的一页时、``cell`` 的等待被取消时调用（:ref:`没看过就过去了的一格`）
     - （无）
   * - ``interrupt() -> None``
     - 只对 kernel 进程发 SIGINT（不发给它的进程组）：结束的是前台格子；监视、格子与监视起的子进程都收不到它，由起它的一方收（见“收束与所有权”）；进程恰好已经不在时什么都不做。写下 ``touched``
     - ``没有正在执行的格子``；``cell-3 还没开始执行：kernel 只在执行格子时接收中断``
   * - ``post(text: str) -> None``
     - 寄一封信：``✉ 来自 <谁>：<text>``，照环境的话的规矩落下，总是 ``wakes``：有一格没结束时进 ``notices``，否则进 ``mailbox``。谁取自连接的署名（``Caller``，
       必有）：是此刻开着的 kernel 的号时写 ``kernel 8（它此刻的描述）``，不是时原样写。说话者是 ``来信·<署名>``，上界 8,192 token；这一封会越线时抛
       ``LetterTooLongError``（``ValueError`` 的子类，公开的错误），什么都不改：``信没有寄出：连同归在同一格里、你已经寄给 8 号的，超出一页 809 token。
       长的写成文件，信里写路径``。``text`` 不能全是空白。记一条 ``letter.posted``
     - ``kernel 正在回收``
   * - ``set_description(description: str) -> None``
     - 把 ``description`` 换成这一句（规矩同 ``daemon`` 的 ``create``：一行，不全是空白；不合时 Runtime 照声明拒收，什么都不改），写下 ``touched``，
       记一条 ``kernel.described``。号不变；这一生环境里只有号，不跟着变
     - （无）：任何状态都可以改
   * - ``restart() -> None``
     - 重启进程，重新执行开机文件；kernel 里的变量与监视随旧进程消失，旧一生先道别，派生的进程再全部收掉
     - ``kernel 还在启动``；``已经在重启``；``kernel 正在回收``
   * - ``recycle(seen: datetime | None = None) -> None``
     - 请 kernel 退出、请余下的停下，再收掉这一生派生的全部进程，结束这个对象。给了 ``seen``（调用的一方看到的 ``touched``）而 ``touched`` 已经不是它时，抛 ``OperatedSinceError``，什么都不改：``这个 kernel 在你看到以后又被操作过（最后操作 15:02:03），没有回收``
     - ``已经在回收``

``submit``、``look``、``interrupt``、``set_description``、``restart`` 与 ``recycle`` 被接受时都把 ``touched`` 写成此刻；被守卫拒绝、或
``recycle`` 因 ``seen`` 对不上而拒绝时不写；``delivered`` 是读的人看了一页，``left`` 是他走了，``post`` 是别人寄来的，都不写。``OperatedSinceError`` 是 kernel 对象公开的错误，远程客户端收到同一句话。
``seen`` 的标题是“看到的最后操作”，说明写着留空就是无条件回收、填看板上的最后操作则那以后有人用过就不收。页面上的
回收都带上它：详情页与列表里勾着的几台取打开确认那一刻的 ``touched``，清理闲置取问出名单那一刻的。

``submit`` 与 ``look`` 的 ``source`` 不能为空字符串；它的标题是“代码”，标了文法 ``python``（检查器里用代码编辑器填）。
它们先读 ``source`` 第一行的格子头（见“格子头”）：语法不对，或 ``look`` 的格子头写了 ``--watch``，``ValueError``，
什么都不交。等谁（``--watch``）它们不读，那是观察者的；``source`` 原样交给 kernel。
``full_output`` 的标题是“完整输出”。``submit`` 还收 ``done_within``、``longest_quiet``（正的秒数，标题“预计多久做完”“最长安静多久”；
省略时取格子头的 ``--done-within``、``--longest-quiet``，只说了一样时另一样取 10 秒），记在 ``Cell.expectation``，发 execute_request 时写进
``metadata['application/vnd.workbench.expectation']``（见“kernel 进程”）；两样都没说时 ``expectation`` 为 None，metadata 里不写。
``restart`` 与 ``recycle`` 撤不回来（``@irreversible``）：检查器里按下先确认。

一眼卡住时（看的代码自己不结束），``glance`` 停在 ``running``，再看被拒；``interrupt`` 只落在主线程，管不到它，出路是
``restart``。

### 历史

每一生一个历史库：IPython 的历史库（SQLite），放在这个 kernel 在守护者临时目录里的子目录下，名为
``history.sqlite``。输入由 IPython 写进 ``history`` 表；每一格的完整输出由 kernel 里的 ``loommux.in_kernel.history`` 写进
``output_history`` 表（见“kernel 里”）。一生一个文件，会话总是一个。

* 只记进历史的格子（``store_history`` 为真，经 ``submit`` 交的都是）；一眼不进历史。
* 一格的输出与 kernel 对象的 ``output`` 是同一份规则（见“读者的翻译”）：同样的一串分段，字原样带转义码，不含环境的话与
  监视的输出。库里存这一串的 JSON。
* 这一格结束（两条收尾消息都到）时写下；结束以后迟到、仍归它的，读回那一行接上（字接在末段的字上）再整行写回。正在跑的那一格的输出还没写进历史，在
  ``output`` 上。
* 这一生结束（重启、回收、守护者退出）时删掉；进程自己退出（``dead``）时留着，直到重启或回收。

``history(first=1, last=None, *, ticket=None)`` 交回 ``list[Entry]``，按格子号排：

* 按格子号翻：从 ``first`` 到 ``last``（含两端；``last`` 省略时到最后一格）。
* 按票号翻：给了 ``ticket`` 时只交回那一格，不能同时给 ``first`` 或 ``last``（``ValueError``）；这张票在这一生里
  没有开始执行过（被中止、丢失、属于上一生，或是一眼）时交回空列表。
* 守护者在命令里用 IPython 的 ``HistoryAccessor`` 读这个文件，不经过格子，也不经过子壳：kernel 忙着、卡住、进程已经
  退出时都照样交回。
* 读的一方用可写的连接打开（``HistoryAccessor`` 就是）。进程死在写库的中途时，库旁边留下一个热日志，SQLite 在读之前
  先把它回滚；只读打开（``mode=ro``）回滚不了，读时报 ``attempt to write a readonly database``。
* 只读（``@modifies()``）：不改状态，观察者收不到新版本。

``Entry`` 的字段：``number``（格子号）、``ticket``（这一格的票号；认不出时为 None）、``source``（输入）、``output``
（完整输出，``list[str | Display]``，同 ``output`` 的一串；什么都没打印时是空列表；还没写进历史时为 None：这一格正在跑，
刚结束、记录线程还没写下，或进程死在这一格）。进程在一格开始时
当场退出（例如 ``os._exit``）时，IPython 的保存线程可能还没写下它的输入，这一格整行都不在。还有 ``status``、``error``、
``full_output``、``started``、``finished``、``asleep``（意思同 ``Cell``）与 ``notices``（这一格的环境的话，同 ``notices``）：取自最近一格的槽位，
已经被覆盖的取自覆盖之前留下的那一份；认不出票号的格子七项都是 None。

``contents(first=1, last=None)`` 交回 ``list[Line]``，范围的写法同 ``history``。``Line`` 的字段：``number``、``ticket``、``head``、
``status``、``started``、``finished``、``asleep``。``head`` 是代码里格子头以后第一行有字的，至多 120 个字，没有这样的一行时是空字符串；其余同 ``Entry``。

记录线程与守护者的读者各自收到一份收尾消息，两边没有先后：``cell`` 醒来的那一刻，这一格可能还没写进历史。

kernel 对象私下留着这一生里每一格被覆盖之前的样子：票号、格子号、状态、错误、``full_output``、起止时刻、睡着的秒数与环境的话（``submit`` 覆盖槽位时
留下），重启时清空；它不在公开状态里。按票号翻查的是这一份与槽位。


## 对象 ``board``

看板：每个 kernel 此刻在干什么、占多少资源，一行一个，像 ``top``。身份固定为 ``board``，有一条只读的命令 ``select``。

行里有三类东西。kernel 此刻的样子（描述、状态、进程号、最近一格、在跑的监视、最后操作）由守护者对每个 kernel 对象的投影
（Hypermorph 的 ``Runtime.views``）提交进来，只在这几项变化时变；这一家的在场由对在场簿的投影提交进来；读数由下面的时钟问来。

守护者每 2 秒（``daemon()`` 的 ``board_seconds``）读一遍每一生的边界（Linux 上是它的 cgroup，见“kernel 进程”），把读数提交进来。读的是文件，不经过 kernel 与格子：kernel 正忙、
卡住、正在重启或进程已经退出时照样读得到。

.. list-table:: 状态
   :header-rows: 1
   :widths: 20 26 54

   * - 字段
     - 类型
     - 含义
   * - ``kernels``
     - ``dict[str, Row]``
     - 按 kernel 的号，每个一行
   * - ``machine``
     - ``Machine | None``
     - 这台机器：守护者最近一轮读到的主机读数；还没读过时为 None

``kernels`` 的键的标题是“kernel”。
``Row`` 的字段，依次是：

* 取自 kernel 对象：``description``（描述：这台 kernel 在做什么，改了描述这一行跟着换）；``status``（状态，取值与标题同
  kernel 对象）；``pid``（进程号，进程不在时为 None）；
  ``launch``（第几次拉起）；``cell``（最近一格的票号，还没交过格子时为 None）；``cell_status``（格子，取值与标题
  同格子的 ``status``）；``watching``（在跑的监视个数）；``touched``（最后操作）；``running``（在跑：前台一格在执行、
  最近一眼还没看完，或有运行中的监视。“在跑”只在这里判，筛选读它）。
* 取自在场簿，按一家（号的第一节相同的那些）：``attendees``（按住：这一家此刻开着的按住连接数之和）；``last_seen``
  （最后见到：这一家在场簿上最晚的 ``last_seen``；这一家没有一条时为 None，这一行在没声明的一组）。新开的一行从在场簿已有的
  那几条补上。
* 读数：``memory_mib``（内存，单位 MiB：这一生的 cgroup 的工作集，即 ``memory.current`` 减去 ``memory.stat`` 的
  ``inactive_file``；含这一生的守夜人，约 12 MiB）；``cpu_percent``（CPU，单位 %：``cpu.stat`` 的 ``usage_usec`` 两轮之差
  除以两轮之间的时间，多核时
  可以超过 100；这一生的第一轮还没有差，为 None）；``at``（读到的时刻：带时区的
  ``datetime``；经网络交出时写成 ISO 8601）。还没有读数时三项都是 None。
  读数照 Linux 写；别的平台读的是什么、与它差在哪里，见 :ref:`平台：两个方向，各有原文与译本` 的译本。

``Machine`` 的字段：``available_mib``（可用内存，MiB）、``total_mib``（总内存，MiB）、``cpu_percent``（CPU，%，0 到
100）。括号里是字段的标题与单位。

* kernel 对象打开（``starting``）时它的行出现；对象结束时行随之消失。
* 每份读数带着它读的是第几次拉起的那一生；与行里的 ``launch`` 不符的放下。重启开始以后、新一生拉起之前，读数为空。
* 进程自己退出（``dead``）以后照样读：那一生派生的进程还在它的边界里，直到重启或回收。
* 哪一台这一轮读不出（平台的读法抛出异常），它的三项留着上一次的，别的 kernel 照常更新，下一轮再读它；开始读不出时写一条日志
  ``kernel.unread``。
* 主机读数（``Machine``）由守护者用 psutil 读：可用与总内存、全机 CPU 两轮之间的占用。

``select(group: Group, condition: Filter) -> list[Pick]``
   只读命令（不改状态，不出版本）：此刻 ``group`` 这一组里合这个筛选的各行（见对象 ``daemon`` 的“筛选”），每一项是
   ``{"kernel": …, "touched": …}``：号，与回收时带上的那一刻（``recycle(seen=)``）。按钮上的字是“挑出合筛选的”，参数的标题是
   “哪一组”与“筛选”。页面的“选中合筛选的”、命令行的 ``board select --group G --condition JSON`` 与回收器问的是同一条规则。
   对 ``undeclared`` 写了 ``away_minutes`` 时抛 ``AwayUndeclaredError``。


## 对象 ``presence``

在场簿：使用者对守护者说“我还在，别收”的地方（``loommux/keeper/housekeeping/presence.py``）。身份固定为 ``presence``。它是给管理员的信号，
不是正确性的合同：没有人声明时一切照旧，回收的 ``seen`` 不核它。声明不问是谁、怎么踩，两种：

* 点一下：公开命令 ``heartbeat(kernel)``；
* 按住：门上的 ``POST /kernels/{kernel}/attend``（见“门”），连接开着算一处。门与守护者同一个进程，开始与结束各向在场簿投一条
  进程内的消息（``Arrived(name, token, host)``、``Left(name, token)``，``Runtime.send``）；对象协议上没有它们。

.. list-table:: 状态
   :header-rows: 1
   :widths: 20 26 54

   * - 字段
     - 类型
     - 含义
   * - ``kernels``
     - ``dict[str, Seen]``
     - 每个声明过在场的 kernel 一条：``attendees``（按住：此刻开着的按住连接数）、``hosts``（宿主：此刻按住它的 MCP 会话各在本机上哪个进程里，进程号从小到大，
       同一个只记一次；认不出的与 ``attend`` 按住的不在里面）、``last_seen``（最后见到：最近一次点一下、
       按住开始或结束的墙上时刻）。没有那一条就是没人声明过：没有信号，不是人走了

``heartbeat(kernel: str) -> None``
   点一下：把这个 kernel 那一条的 ``last_seen`` 写成此刻（没有那一条时新开一条，``attendees`` 为 0）。按钮上的字是
   “我还在，别收”，参数的标题是“kernel”。说明建议半分钟一次。

   * ``kernel`` 不是此刻开着的 kernel（没有这个号，它是 ``daemon``、``board``、``presence``，或它正在回收）时抛
     ``NotAKernelError``（``ValueError`` 的子类，公开的错误），什么都不改。

* 认不认得这个号，在命令与消息里同步地问守护者：它此刻是不是开着、不在回收的 kernel（``application._is_kernel``）。
  刚申请的 kernel 马上认得。号不再发给别人，一条只记号，不记是哪一生。
* 按住的消息：``Arrived`` 对此刻开着的 kernel 记下这个记号、写 ``last_seen``，否则不理；``Left`` 摘掉这个记号、写
  ``last_seen``，不认识的记号不理（回收了的那一台的连接迟到的“走了”什么都不改）。``attendees`` 是记号数。
* 目录变了时（守护者把 ``Runtime.directory()`` 接到它的私有入口），记着的号此刻已经不是开着、不在回收的 kernel 的，那一条删去。


## kernel 里

每个 kernel 开机时加载监视登记处（IPython 扩展 ``loommux.in_kernel.prelude.watches``），用户命名空间里有 ``watches``：

.. code-block:: python

   watches.start("pipeline", pipeline.run())         # 登记一个监视，立即返回 Watch
   watches.start("ready", pipeline.ready.wait())     # 等一个事件
   watches.start("test", run_tests(), full_output=True);  # 醒来那一页整段交付它的输出；分号让 IPython 不显示交回的 Watch
   watches.start("check", run_check(), background=True, done_within=97);   # 此刻不等：预计 97 秒后有结果（上次 88 秒加一成），过了还在跑就亮 ⏰
   watches.start("web", dev_server(), service=True); # 服务：登记它的那一格不等它，不亮 ⏰，每 20 格巡检
   watches["check"].background(290)                 # 改约：预计还要 290 秒；普通的约过以后成为带约定的
   watches["ready"].cancel()                         # 取消；它以 cancelled 结束（格子与看一眼里都可以）
   watches                                            # 各监视的名字与状态

* 监视是一个有名字的 awaitable，作为 kernel 事件循环上的任务运行。名字在监视运行期间唯一：同名的还在运行时，
  ``start`` 抛 ``ValueError``；结束以后可以用同一个名字再登记，新的覆盖旧的槽。
* 结束的监视照格子退场：主壳上进历史的一格在 ``pre_run_cell`` 到 ``post_run_cell`` 之间结束的，下一格
  的 ``pre_run_cell`` 时从登记处拿掉；两格之间结束的，再下一格。拿掉以后 ``watches[名字]`` 抛 ``KeyError``，说明还没有登记
  或已经退场；``Watch.output()`` 抛 ``LookupError``。守护者认一格结束要等回复与 idle 都到，比 ``post_run_cell`` 晚，
  落在两者之间结束的，登记处多留一格，它的 ``output()`` 读不到槽时同样 ``LookupError``。
  守护者那一侧还多留结局没送到的（见 kernel 对象的 ``watches``），只为把信送到；登记处不知道送没送到，照格子退场。
* 监视打印、展示的内容，以及不为 None 的返回值，进入它的 ``output``。返回正常为 ``ok``；抛异常为 ``error``，
  ``error`` 是 ``类型: 消息``，回溯进入 ``output``，从被登记的那段代码起，不含登记处自己 ``await`` 它的那一帧；被取消为
  ``cancelled``。
* ``full_output`` 随 ``registered`` 旁路消息交给守护者，记在 ``Watch.full_output`` 上。
* ``background=True`` 与 ``done_within``（零或正的有限秒数）一起说此刻不等、预计多久有结果，作为 ``remind`` 随 ``registered`` 交过去；
  ``service`` 也随它交过去。``background`` 与 ``service`` 同时给、``background=True`` 没写 ``done_within``、只写 ``done_within`` 不写 ``background``、
  ``done_within`` 不合法时 ``ValueError``；``background`` 不是布尔时 ``TypeError``，说出该怎样写，写了不认的参数也是 ``TypeError``；都不登记，交来的协程关掉。
  ``Watch.background(done_within)`` 发一条 ``remind`` 旁路消息，格子与看一眼里都可以调用；对服务、对已经结束的监视、秒数不合法时
  ``ValueError``。规矩见 :ref:`约定与安灯：活过了等待的监视`。
* ``elapsed``（零或正的有限秒数，默认 0）是登记以前这件事已经跑了几秒（单调钟上的，不算电脑睡着的），随 ``registered`` 交过去，``Watch.started`` 照它往前推；``remind`` 不受它影响。不合法时
  ``ValueError``，不登记，交来的协程关掉。
* ``Watch.cancel()`` 对还在跑的监视先发一条 ``cancelling`` 旁路消息，再送出取消：取消要等事件循环转到它才落地，在一格里调用
  时那是这一格跑完以后，请求此刻就告诉守护者。请求发出以后，协程在取消落地之前就返回了（它等的事恰好已经完成），监视也以
  ``cancelled`` 结束：它交回的值不显示、不记进 ``result``，不送 📬。
* 长时间的同步工作放进线程或子进程，再以线程安全的方式置位事件：同步阻塞会占住事件循环，所有监视随之停住。

每个 kernel 开机时还加载 ``loommux.in_kernel.wakeup``（IPython 扩展），它在主线程上的第一格执行之前（``pre_run_cell``）登记
一次：一对 socket，一端以 ``signal.set_wakeup_fd`` 登记，另一端挂在主线程的事件循环上读走。子壳线程里触发的
``pre_run_cell`` 不登记，也不摘掉钩子。没有它，异步格子被中断时，处理函数要等事件循环因为别的事醒来才运行。它不改
任何信号的处理方式。

以及 ``loommux.in_kernel.interrupt``（IPython 扩展）：中断落在开头的钩子里也结束这一格（:ref:`落在开头钩子里的中断`）。

* 加载时包住实例上已有的 ``shell.events.trigger``（链着前一层）。主线程上的 ``pre_execute`` 与 ``pre_run_cell`` 由它照
  IPython 的样子依次调回调：回调抛 ``KeyboardInterrupt`` 时不打印，记下一笔，接着调下一个；别的异常照 IPython 打印回溯。
  别的事件、别的线程原样交给前一层。``pre_execute`` 开头清掉那一笔。
* 它在 ``shell.ast_transformers`` 末尾加一道变换：主线程上记过一笔时，清掉它，把这一格的正文换成一句
  ``raise KeyboardInterrupt("中断落在正文执行之前，这一格的代码一行也没有执行")``，位置是原来的第一条语句。这一格以
  ``KeyboardInterrupt`` 的错误结束，``execute_reply`` 照常，原文照常进历史。
* 异步格子执行时 ipykernel 换上的处理函数不抛 ``KeyboardInterrupt``，中断照旧是一次取消，它不经手。

以及 ``loommux.in_kernel.reply``（IPython 扩展）：每个执行请求都有回执（:ref:`回执一定发出`）。

* 加载时包住 ``kernel.session.send``（链着前一层），记下哪些请求发出了 ``execute_input``、哪些已经有了 ``execute_reply``；
  把 ``kernel.shell_handlers["execute_request"]`` 换成一层包装。
* 处理函数冲出 ``KeyboardInterrupt`` 或 ``Exception``、这次请求还没有回执时补一份：主线程上先把 SIGINT 设为忽略；IPython
  还没推进格子号（中断落在正文之前）而这次请求已经发出 ``execute_input``、``store_history`` 为真、源码不空时，原文存进历史、
  格子号加一；经 IPython 的 ``showtraceback`` 在 iopub 上发出错误，再发 ``status`` 为 ``error`` 的回执（``execution_count``
  照这一格，metadata 取 ``init_metadata``）；写一条 ``cell.reply_supplied``（``number``、``landed``：``before``、``after``；不计号的执行分不出前后，记 ``uncounted``，中断的话也不改写）。
  然后正常返回，ipykernel 照常发 idle。
* 错误：中断落在正文之前是 ``KeyboardInterrupt: 中断落在正文执行之前，这一格的代码一行也没有执行``（与
  ``loommux.in_kernel.interrupt`` 同一句）；落在正文之后是 ``KeyboardInterrupt: 中断落在正文执行之后、回执发出之前：正文已经执行到头，成败看上面的输出``；
  别的异常是它自己的名字与话。
* 回执已经发出以后冲出来的，原样交还 ``dispatch_shell``：一个请求只有一份回执。

以及 ``loommux.in_kernel.underscore``（IPython 扩展）：不进历史的执行（``info.store_history`` 为 False，例如看一眼），最后一行的值
照常显示，不记下：``_``、``__``、``___``、``_n``、值缓存 ``_oh`` 与 ``%history -o`` 读的那一份都不变。同时在别的线程上执行的前台格子照常
记。使用者在一眼里自己给 ``_`` 赋的值留下。

以及 ``loommux.in_kernel.quiet``（IPython 扩展）：不进历史的执行，最后一行的值显示与否只看它自己转换以后的源码是否以
分号结尾；进历史的执行照 IPython 读历史里最后一格，那正是它自己。

以及 ``loommux.in_kernel.pager``（IPython 扩展）：``obj?``、``obj??`` 的说明（IPython 的 ``show_in_pager`` 钩子）直接打印到
标准输出，取它的 ``text/plain``，不分页；它于是是那一格或那一眼的输出。ipykernel 原来把它写成 ``execute_reply`` 的 page payload，
不经 IOPub。

以及 ``loommux.in_kernel.history``（IPython 扩展）：把每一格的完整输出写进这一生的历史库。

* 加载时包住 kernel 的 ``session.send``（kernel、展示、displayhook、标准输出与标准错误共用这一个 session）：交出
  原来的结果之前，把这条消息放进一个队列，此外什么都不做。
* 一个记录线程从队列里取，用读者的 ``Translator`` 翻译。``execute_input`` 发出时，``kernel.get_parent()`` 是这次
  请求：它的 ``store_history`` 为真（且不是 ``silent``）时，以（会话, ``execute_input`` 带的格子号）登记这个父消息号。
* 这一格结束时，把它攒下的一串分段以 JSON 写进 ``output_history``；结束以后迟到的，等队列空下来，读回那一行、照同一条
  规则接上（``contract/segments.py`` 的 ``joined``），再整行写回（``ON CONFLICT DO UPDATE SET output = excluded.output``）。这张表只有
  记录线程一个写者。正在跑的格子不写。
* 记录线程自己的连接 ``synchronous=OFF``：这个库只需要挺过 kernel 进程的死亡。
* ``history.reader()`` 交出只读的入口 ``Reader``：``numbers()`` 是这一生进了历史的格子号，从小到大；``parts(n)`` 是第 ``n`` 格的一串分段。这一格已经结束：
  它在历史库里的输出，加上结束以后迟到、还没拼上的；正在跑：记录器此刻攒下的。读之前往记录线程的收件箱放一个路标，等记录线程处理到它（至多 5 秒，
  过了 ``TimeoutError``）：读这一下开始之前发出的消息，都已经翻译、该写的都已经写下。``n`` 不是这一生进了历史的格子（一眼、还没开始执行、属于上一生）时
  ``KeyError``。交出的 bundle 是拷贝，不与记录线程共享。主壳与子壳里都能读。记录器没有加载成时，``reader()`` 抛 ``RuntimeError``。

以及 ``loommux.in_kernel.prelude.outputs``（IPython 扩展）：读这一生每一格的输出（:ref:`在 kernel 里读这一生的输出`）。

* 它把 ``Out`` 放进用户命名空间（``%who`` 不列它），换下 IPython 给值缓存 ``_oh`` 起的同名别名；值缓存照旧在 ``_oh``、``_n``
  与 ``_``，displayhook、``%history -o`` 与 ``%reset -f out`` 照常：

  .. code-block:: python

     Out[3]          # In[3] 那一格看得见的全部输出（str）：终端的原文剥字，图处是它的 text/plain，规则同醒来那一页
     Out.raw(3)      # 原样的一串分段（list）：字是 str，带着转义码；图是 IPython 的 RichOutput，带着 bundle（.data）

  ``Out[3]`` 交回 ``str`` 的子类：作为一格或一眼的最后一个表达式时照原文显示（不带引号，不把换行写成 ``\n``，末尾的一个换行
  不再多显示一行），``repr()`` 仍是标准的字面量。``Out.raw`` 的图会显示自己：作为一格或一眼的最后一个表达式，那张图再展示一次；整格照先后重放写
  ``for p in Out.raw(3): print(p, end="") if isinstance(p, str) else p.display()``。
* 它是一个映射，格子号到那一格的输出，列的是 ``Reader.numbers()``；读一格经 ``Reader.parts(n)``，``KeyError`` 与 ``TimeoutError`` 原样抛出。``n`` 不是 ``int``
  （``True`` 也不算）时 ``TypeError``。
* 记录器没有加载成时，这个扩展加载出错，IPython 报出 ``RuntimeError``，``Out`` 仍是值缓存的别名。

以及 ``loommux.in_kernel.header``（IPython 扩展）：在 IPython 的输入转换（``input_transformers_cleanup``）里化掉第一行的
格子头（见“格子头”）。

* 第一行是语法正确的格子头、第二行不是另一个格子头时，第一行换成一个空行，回溯的行号仍按写下的格子数；第二行以
  ``%%`` 开头（例如 ``%%bash``）时直接交出第二行起的正文：cell magic 要在第一行才认得。
* 别的情形（语法不对、格子头不在第一行、两行格子头）原样留着，IPython 会把它当成 cell magic ``loommux`` 交给
  同名的魔法，它只报 ``UsageError``，说清格子头要怎样写。
* 它是纯函数：IPython 可能对同一格转换不止一次。

以及 ``loommux.in_kernel.verbatim``（IPython 扩展）：从 IPython 的清理转换（``input_transformer_manager.cleanup_transforms``）里
摘掉 ``classic_prompt`` 与 ``ipython_prompt``。以 ``>>>``、``...``、``In [n]:`` 开头的行原样执行：cell magic 的正文与字符串里的
照原文到达，粘贴的会话记录得到 ``SyntaxError``。开头的空行与公共缩进照旧去掉，格子头照旧化掉
（:ref:`交来的就是要跑的：不剥提示符`）。

以及 ``loommux.in_kernel.sideband``（IPython 扩展）：环境的话带上说话的地方。它包住 ``shell.display_pub.publish``：数据里有
notice 的 MIME、metadata 里还没有 ``spoke`` 时，取这一刻的调用栈，滤掉框架的帧（见“环境的话的上界”），写进
``metadata[NOTICE_MIME]["spoke"]``，其余原样交出。

以及 ``loommux.in_kernel.lifeline``（IPython 扩展）：守护者不在了，这一生自己收掉。用哪一种边界的守夜人，照环境里的 ``LOOMMUX_BOUNDARY``。
下面写的是原文 ``systemd_scope`` 的做法；``process_tree`` 在 Linux 与 macOS 上的守夜人怎样核对、怎样等、怎样收，见 :ref:`进程树在 Linux 上` 与 :ref:`macOS 的译本`。

* 它在 ipykernel 的 ``initialize()`` 里加载，那时父进程轮询还没启动。守护者的进程号取 ``IPKernelApp.parent_handle``
  （jupyter_client 交的 ``JPY_PARENT_PID``）；为 0 时什么都不做。这一生的 cgroup 取 ``/proc/self/cgroup``；它不是一个
  scope，或与守护者的 cgroup 相同时，什么都不做。这一生的目录是连接文件所在的目录（套接字、连接文件、历史库）。
* ``os.pidfd_open`` 守护者，再核对 ``os.getppid()`` 仍是守护者。打不开（进程已经不在）或核对不成立：删掉这一生的目录，
  守护者的临时目录里没有别的一生、只剩 ``code/`` 时也删掉，再对 cgroup 写 ``cgroup.kill``。
* 否则在自己的会话里拉起守夜人：守护者的解释器 ``-I -S`` 运行 ``loommux/platforms/systemd_scope/warden.py`` 这个文件，参数是 pidfd、
  cgroup 目录与这一生的目录；pidfd 经 ``pass_fds`` 交给它，标准输入输出接 ``/dev/null``。kernel 随即关掉自己那份 pidfd。
  守夜人的进程号写进这一生的目录（``warden``）。拉起以后才把 ``app.poller`` 设为 None：ipykernel 自己的父进程轮询不再启动；它答应 ``shutdown_request``
  时设的 ``exit_now``（0.1 秒以后停主循环）押后，收自己进程组里后代的那一段换掉，换成依次等前台那一格收完尾、照登记的先后等登记过的收场、设 ``exit_now``、
  给自己进程组里的后代发一次 SIGTERM（:ref:`收掉以前先道别`）。没拉起来时什么都不改，登记过的也不会被等。
* ``lifeline.before_leaving(farewell)``：登记一样收场，``farewell`` 是不带参数、交回 awaitable 的函数，在控制线程的事件循环上调用。``watches`` 开机时登记
  的那一样取消还在跑的监视，等它们结束。
* 守夜人等 pidfd 变得可读（守护者退出），然后删掉这一生的目录，守护者的临时目录里只剩 ``code/`` 时连它一起删，最后对 cgroup 写 ``cgroup.kill``
  （它自己也在里面）。

以及 ``loommux.in_kernel.prelude.kernels``（IPython 扩展）：连回守护者，管别的 kernel。它把 ``Kernels`` 放进用户命名空间（``%who``
不列它）：

.. code-block:: python

   b = await Kernels.create("跑测试")      # 申请一个 kernel，交回它的句柄；号在 b.descriptor.object_id
   build = await Kernels.get("7/1")        # 守护者目录里任何对象的句柄：kernel（写号）、daemon、board
   Kernels.id                              # 这个 kernel 的号
   await Kernels.set_description("跑全量") # 改这个 kernel 的描述
   await Kernels.post(8, "改完了")         # 给 8 号写一封信

* ``id`` 取环境里的 ``LOOMMUX_KERNEL``，``url`` 取 ``LOOMMUX_URL``（没有时为 None），见“kernel 进程”。
* 模块顶层只导入标准库与 ``loommux.contract``。第一次用时才导入 Hypermorph，用 ``Workbench.connect(url, caller=id, http=…)``
  连上，连接池 ``trust_env=False``。只连一次：并发的第一次共用这一次；等它的那一位被取消只是它走开，连接照样建成；没连上
  （抛异常）时腾空，下一次用时再连。主壳、监视与子壳（看一眼）里都能用，第一次连可以发生在其中任何一处。
* ``create(description, cwd=None, parent=None)``：``cwd`` 省略时取这个 kernel 的 ``os.getcwd()``，相对路径按它解析成绝对路径，连同
  ``description``、``parent`` 交给 ``daemon`` 的 ``create``，再交回它发的号的句柄。放进自己的组写
  ``parent=Kernels.id``。守护者拒收时抛同名的公开异常（``NoParentError``）：通用的句柄交来的是 ``RemoteCommandError``，
  按这个共享的类型还原。
* ``set_description(description)``：取自己（``id``）的句柄，按它的 ``set_description``。
* ``post(kernel, text)``：取 ``kernel`` 号（整数或字符串）的句柄，按它的 ``post``；署名就是连接的 ``caller``。没有这个号抛
  ``ObjectNotFoundError``，装不下抛 ``LetterTooLongError``（还原同上）。
* ``url`` 为 None 时，``get``、``create``、``post`` 与 ``set_description`` 抛 ``RuntimeError``，说清守护者没有交出地址、托管时怎样给。
* 显示为两行：号、地址与连没连上，以及怎样用。

以及 ``loommux.in_kernel.prelude.heredoc``（IPython 扩展）：``<<TAG`` 把下面一段文字原样当作一个 ``str``
（:ref:`heredoc：一段原样的文字当作一个值`）。

.. code-block:: text

   apply_patch(<<PATCH, cwd=project)
   *** Begin Patch
   ...
   PATCH

* 认得的是 ``<<TAG``、``<<'TAG'``、``<<"TAG"``，三种意思相同，``<<`` 与名字之间没有空白，前面是还缺一个值的地方：``( [ { , = :``、
  运算符与比较符、``;``、``@``，或 ``return``、``yield``、``in``、``is``、``and``、``or``、``not``、``if``、``elif``、``else``、``while``、
  ``assert``、``await``、``raise``、``from``。别处的 ``<<`` 照旧；字符串、注释、以 ``!`` 或 ``%`` 开头的语句里的不认。格子头以后第一行以
  ``%%`` 开头时整格不碰。
* 正文从下一行起，到只有 ``TAG`` 的一行为止（末尾的空白不计），每行连同换行；``TAG`` 后面跟着零个或几个 ``)`` 的一行也是收尾。
  收尾顶格，正文原样；缩进与开头那一行相同，正文各行去掉这段缩进，没有它的行不变。一行上有几个时，正文照先后各读一段。开头那一行
  以反斜杠续行时，正文从续完的那一行的下一行起，缩进仍按写着 ``<<`` 的那一行。
* 收尾那一行的右括号交给外面那句 Python：开头那一行（逻辑行：反斜杠续上的、三引号跨过的都算）读完时，它自己开的、还开着的括号里，
  从最里面往外，是 ``(`` 就交出一个，碰到 ``[`` 或 ``{`` 就停；一行上有几个时，按收尾的先后交。剩下的丢掉。更早一行开的括号不算。
* 收尾带了右括号的一格，执行完（``post_run_cell``，解析失败的也算）在那一页上说一句：哪个 ``<<TAG``、写了几个、交出去了还是丢掉了，
  再说收尾只写名字就行。几个 heredoc 都带时合成一句；同一格转换几次也只说一次；看一眼同样。
* 没有收尾时 ``SyntaxError``，指着没有收尾的那个 ``<<``；这一格不执行。
* ``In[n]`` 里是转换以后的源码，正文处是一个名字；名字也在 ``builtins`` 里，``exec(In[n])`` 因此照样执行。``%who`` 不列它。
* 转换以后行数不变：那一处是一个名字 ``__TAG_<编号>__``，正文与收尾的各行是注释，交出去的右括号写在收尾那一行的注释前面；同一个
  ``TAG`` 的同一段正文在这一生里总是同一个名字。
  AST 变换把它换成 ``str`` 常量。输入转换排在 ``input_transformers_cleanup`` 的最前。

环境（开机文件装进 kernel 的代码）对使用者说话用：

.. code-block:: python

   from loommux import notify
   notify("⚠ 可用内存跌破 2G")
   notify("· 平静", wakes=False)             # 不叫醒正等着这台 kernel 的人

   from loommux import speaker
   说 = speaker("训练进度", budget=50_000)   # 登记：名字、这一格至多说多少 token；登记的地方记下
   说("epoch 3/10 …", wakes=False)           # 叫不叫醒，每一句自己说
   说("loss 变成 NaN 了")

这一句进入 kernel 对象的 ``notices``（格子跑着时）或 ``mailbox``（没有格子在跑时），不混进格子的输出。它发的是 workbench 的 notice 约定：一条展示消息，MIME
类型 ``application/vnd.workbench.notice``，内容是这一行，同一个 bundle 附着 ``text/plain``。环境的代码不必导入
loommux，照约定发这条消息就行（体征就是这样做的，loommux 0.4 也照同一条约定读）；附着的 ``text/plain`` 让不认得
notice 的前端照样显示这一行。

约定的 metadata（都可以省略）：``metadata["application/vnd.workbench.notice"]`` 是一个字典，``speaker``（名字）、
``budget``（这个说话者每格至多说多少 token，叫醒人的与不叫的各算各的，省略时 8,192）、``registered`` 与 ``spoke``（登记的地方、说话的地方：
traceback 样式的行 ``File "<路径>", line <行>, in <函数>``，最里面的在最后）、``wakes``（这一句叫不叫醒正等着这台 kernel 的人：``false`` 是不叫，
省略与别的值都是叫）。``speaker()`` 交回的函数每句都带上
前三样；``spoke`` 由 ``loommux.in_kernel.sideband`` 补上；``wakes`` 只在不叫时写。loommux 自己说的两种都不叫：heredoc 收尾的提醒、历史没记全。
开机文件执行时说的话发生在守护者开始听这个 kernel 之前（就绪探测会读掉这段时间的消息），读不到；环境要说的话，
从开机以后的格子开始说（例如挂在 IPython 的 ``post_run_cell`` 事件上）。


## 旁路消息

监视对守护者说的控制话，是 MIME 类型为 ``application/vnd.loommux.watch+json`` 的展示消息（``display_data``，
``raw=True``），内容是一个 JSON 对象。环境的话不在这里，它走 workbench 的 notice 约定（见"kernel 里"）。

.. list-table::
   :header-rows: 1
   :widths: 34 26 40

   * - 内容
     - 发在谁的父消息头下
     - 含义
   * - ``{"event": "registered", "name": …, "msg_id": …, "full_output": …, "remind": …, "service": …, "elapsed": …}``
     - 登记它的那一格
     - 一个监视登记了；它此后的输出用 ``msg_id`` 作父消息号；``full_output``、``remind``（秒数或 null）与 ``service`` 是登记时说的，``elapsed``
       是登记以前这件事已经跑了几秒
   * - ``{"event": "done", "name": …, "status": …, "error": …}``
     - 监视自己
     - 监视结束；``status`` 为 ``ok``、``error`` 或 ``cancelled``
   * - ``{"event": "remind", "name": …, "seconds": …}``
     - 改约它的那一格（或那一眼）
     - 一个监视改约：``seconds`` 秒以后再看；父消息对上的格子是改约它的那一格
   * - ``{"event": "cancelling", "name": …}``
     - 不看
     - 有人请求取消一个监视，取消还没落地


## 动静

正在等一件事的代码看见那件事动了，发一条 MIME 类型为 ``application/vnd.workbench.activity`` 的展示消息：内容不看，不附 ``text/plain``，
只看它发在谁的父消息头下。约定的家在 workbench 的 ``.aktant/notifications/docs/design.md``，说话的一方一秒至多说一次。

* 父消息是一格或一眼，写它的 ``moved``；是一个监视，写那个监视的。它已经结束、不在槽位上或没有登记时不理。
* 它不是输出：``output``、``Out`` 与历史里没有它，同一个 bundle 里别的内容也不取。
* ``cell_part``、``glance_part``、``watch_part`` 包含 ``moved``，所以它算动静，重拨等这一格、这一眼、这个监视的静默闹钟。
* loommux 的 ``cell``、``look``、``wait`` 在守护者拉起的 kernel 里等时照它说：看的那一部分（``on``）每变一次说一声，第一帧不算，相隔不到一秒
  的合成一声，等待结束时欠着的补上。不在这样的 kernel 里、或者是门在等时不说。


## 读者的翻译

读者同时读一个 kernel 的 iopub 与 shell 通道，把消息译成事件交给 kernel 对象。它知道两种地址：

* 格子：监督调用 ``execute`` 得到父消息号，在下一个 ``await`` 之前交给读者，与票号对上。``execute`` 自己拼 execute_request
  （``code`` 是源码，``silent`` 假、``store_history`` 真、``user_expressions`` 空、``allow_stdin`` 与 ``stop_on_error`` 假），这一格的
  ``expectation`` 不为 None 时写进 ``metadata['application/vnd.workbench.expectation']``：``{"done_within": 秒, "longest_quiet": 秒}``，
  秒数从这条消息头的 ``date`` 算起（workbench 的第三条约定，:ref:`期限往里说一层`）。
  一眼也是这样一个地址，票号是 ``look-N``；它的事件落在 ``glance`` 与 ``glance_output`` 上，不改 ``status``。
* 监视：读到 ``registered`` 旁路消息时，把监视的 ``msg_id`` 与名字对上。

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - 消息
     - 事件
   * - iopub ``execute_input``，父消息是格子
     - ``CellRunning(ticket, number, at)``，``number`` 是它带的格子号，``at`` 是它头里的 ``date``
   * - iopub ``stream``
     - ``CellOutput`` 或 ``WatchOutput``，内容原样
   * - iopub ``display_data``、``execute_result``，不是旁路消息
     - 同上。bundle 带着位图（``image/png``、``image/jpeg``、``image/webp``、``image/gif`` 至少一种）时内容是一张图
       ``Display(data=整个 bundle)``；否则是 ``text/plain`` 加换行，没有 ``text/plain`` 时不出事件。``update_display_data``
       与 ``clear_output`` 不出事件
   * - iopub ``error``
     - 同上，内容是回溯，原样；父消息是格子时记下 ``ename: evalue``
   * - shell ``execute_reply``、iopub ``status: idle``，父消息是格子
     - 两条都到时 ``CellFinished(ticket, status, error, at)``；``status`` 取自回执，``at`` 是两条头里 ``date`` 较晚的那个
   * - 旁路 ``registered`` / ``done`` / ``remind`` / ``cancelling``
     - ``WatchStarted(name, ticket, full_output, at, remind, service, elapsed)`` / ``WatchFinished(name, status, error, at)`` /
       ``WatchReminded(name, seconds, at, ticket)`` / ``WatchCancelling(name, at)``；``ticket`` 是这条消息的父消息对上的格子
       （一眼、开机文件或认不出时为 None），``at`` 是这条消息头里的 ``date``；``remind`` 不是数时当作没约，
       ``elapsed`` 不是数时当作 0
   * - 带 ``application/vnd.workbench.notice`` 的展示消息
     - ``Notice(text, speaker, budget, registered, spoke, wakes)``，后五样取自约定的 metadata（见“kernel 里”）；同一个 bundle
       里的 ``text/plain`` 不另成输出
   * - 带 ``application/vnd.workbench.activity`` 的展示消息
     - ``CellMoved(ticket, at)`` 或 ``WatchMoved(name, at)``，``at`` 是它头里的 ``date``（见“动静”）；同一个 bundle 里别的内容不另成输出
   * - 不是消息：译出 ``CellFinished`` 或 ``WatchFinished`` 时
     - ``WorkingDirectory(path)``，读者读 ``/proc/<进程号>/cwd``，排在那个结束事件前面：一格、一眼、一个监视交回时
       ``cwd`` 已经是此刻的；进程已经不在、读不到时不出

父消息号对不上任何地址的消息（例如就绪探测的 ``kernel_info``）丢弃；notice 不看父消息号。


## kernel 进程

这一节照原文写：Linux 的设施，``systemd_scope`` 的边界；``process_tree``、macOS 的译本与 Windows 留的口不同在哪里，见 :ref:`平台：两个方向，各有原文与译本`。

* 命令行：``systemd-run --user --scope --quiet --collect --description="loommux <号> · 守护者 <守护者的进程号>"``（号只在一个守护者里唯一，
  几个守护者同时在跑时，进程号认出是哪一台），后接守护者的解释器运行 ``<守护者的临时目录>/code/<第几份>/loommux/in_kernel/launch.py``，参数
  ``-f <连接文件>``、``--HistoryManager.hist_file=<这个 kernel 的子目录>/history.sqlite``，每个开机文件一个
  ``--IPKernelApp.exec_files=<路径>``。systemd-run 把自己放进一个新的 scope 以后 exec 成 kernel，进程号不变。
* 守护者托管时把盘上的 ``loommux`` 包拷进自己的临时目录，``code/1/loommux``，此后每一生（拉起与重启）从它起，直到 ``refresh_code`` 换上另一份：不拷 ``web/``，``browser/`` 是指回原处的符号链接，
  ``.pyc`` 与修改时刻一起拷。源码树或 site-packages 后来怎样变，不说那一声都到不了 kernel。
* 入口 ``launch.py`` 先把自己所在的目录从 ``sys.path`` 上拿掉，从那一份导入包根 ``loommux``，不把那一份留在 ``sys.path`` 与环境变量里：kernel 里的 ``loommux``
  与它晚导入的子模块都出自那一份，kernel 派生的进程读它们自己环境里的。再以 ipykernel 的入口启动，给每个扩展添一个 ``--ext``，照 ``launch.py`` 的 ``EXTENSIONS``
  的先后；一个扩展加载出错，IPython 报出来，接着加载下一个。
* 每一生的 scope 里除了 kernel 还有一个守夜人进程（见“kernel 里”）；它的进程号写在这一生的目录里（``warden``）；这一生结束时它随 ``cgroup.kill`` 一起收掉。
* 收一生以前先道别：给 kernel 发 SIGINT，在 control 通道上发 ``shutdown_request``（重启时 ``restart`` 为真），等它的进程退出，至多 3 秒
  （``LEAVE_SECONDS``）；kernel 停下线程以前，等前台那一格收完尾，取消还在跑的监视并等它们结束，给自己进程组里的后代发一次 SIGTERM。再给边界里除 kernel 与
  守夜人以外还在的每个进程发 SIGTERM，等到一个不剩，至多 1 秒（``FOLLOW_SECONDS``）。然后不论成没成都收边界。进程已经自己退出的从边界的 SIGTERM 起；还没
  就绪的不道别。收完记 ``kernel.ended``：``launch``（收的是第几次拉起的那一生）、``left``（请过以后 kernel 自己走了没有；没有请过它的为 None：本来就不在、
  还没就绪、或有人催守护者快走而还没轮到请它）、``killed``（强收时还剩几个，不算守夜人；数不出时为 None）、``seconds``。道别里出的错另记一条 ``crash``。试开（``refresh_code``）的不记。为什么是这个
  次序见 :ref:`收掉以前先道别`。
* 一台开始回收，它组里的子 kernel 随即开始，不等它走完。守护者退出时，不再受理申请（``daemon`` 的 ``create`` 抛
  ``KeeperLeavingError``），每一台都记成 ``stopping``，各自道别、收完；第二次停下的请求打断全部道别，直接收边界。还没就绪的那一台按了回收就不再等它就绪。
* 重启是两步：停下旧的一生（道别、写 ``cgroup.kill``、停进程、关掉连着它的客户端、删掉历史库及其日志文件），再用同一份连接信息起新的一生，
  另建一个客户端：上一生剩在通道里的消息，不论几条，都不算新一生的回答。
  回收与守护者退出时同样删掉历史库。进程自己退出时不删。
* 每一生（拉起或重启一次）一个 scope，守护者在 kernel 就绪以后从 ``/proc/<进程号>/cgroup`` 读出它的路径。就绪之前不读：
  systemd-run 刚被 exec 起来时还在守护者自己的 cgroup 里，那时读到的路径若当成这一生，收它就收掉了守护者。读到的
  必须是一个 scope、且不是守护者自己的 cgroup，否则这一生以 ``failed`` 结束。拉起到一半失败、还没记下这一生时，停下之前
  从 kernel 进程找：每 2 毫秒看一次，直到它进了自己的 scope、它已经退出（``waitid`` 带 ``WNOWAIT``，看而不收），或等满 5 秒
  （``SETTLE_SECONDS``）；之后才收。这一生结束时（重启前、回收、守护者退出），道别以后守护者先对它写 ``cgroup.kill``，再停下 kernel；
  scope 已经被 systemd 收走（里面没有进程了）时 ``cgroup.kill`` 什么都不做。
* systemd 用户实例不在（systemd-run 开不了 scope）时，kernel 没回答就退出了；守护者用同样的参数再开一次 scope 接住
  systemd-run 的话，kernel 对象的 ``error`` 是 ``RuntimeError: systemd-run 开不了 scope：<它的原话>``，例如
  ``Failed to connect to bus: No such file or directory``。只在没等到就绪时这样做。
* 环境变量继承守护者，另加 ``PYTHONUNBUFFERED=1``：输出按块缓冲时，静默闹钟会把正常打印的进程看成沉默。
* ipykernel 在构造 shell 时改写的六项，kernel 里第一批扩展当场改回：``FORCE_COLOR``、``CLICOLOR_FORCE``、``CLICOLOR``、``TERM``
  与拉起时守护者交来的相同，那里没有的这里也没有；``PAGER``、``GIT_PAGER`` 是 ``cat``。开机文件在这之后执行，里面设的照旧作数
  （:ref:`子进程的环境：上不上色由程序定，分页写明`）。
* 环境里还有守护者交给这一生的三样事实，拉起与重启时都写：``LOOMMUX_BOUNDARY`` 是这一生的边界（``daemon`` 的 ``boundary``），kernel 里的
  守夜人扩展照它起那一种的守夜人；``LOOMMUX_KERNEL`` 是这个 kernel 的号（描述会改，不写进环境）；守护者有地址
  （``daemon`` 的 ``url``）时 ``LOOMMUX_URL`` 是它，没有时从继承来的环境里去掉 ``LOOMMUX_URL``：守护者可能开在另一个
  守护者的 kernel 里，这一生不连到祖辈那里去。
* 通信走 ipc 传输。套接字与连接文件放在守护者的临时目录里，每个 kernel 一个子目录，拉起时建，名字是它的号（``/`` 写成 ``-``）；守护者退出时整个目录删除，来不及
  删时由每一生的守夜人删掉自己那个子目录，最后一个删掉整个目录。
* 进程退出用 pidfd 发现，退出码用 ``waitid`` 带 ``WNOWAIT`` 读，不收尸：僵尸占着进程号，直到这一生由重启或回收结束、停进程时才收
  （:ref:`这一生的边界`）。监督主动重启或回收时先撤下这一监听，只有进程自己退出才使对象变成 ``dead``。
* 每一生就绪以后，守护者在 control 通道上申请一个子壳（``create_subshell_request``），一眼发进它；子壳随这一生结束。
  control 通道在这一生里只做两件：就绪时问的这几句，与道别时的 ``shutdown_request``。中断是发给 kernel 进程的信号，看板读 cgroup。


## 观察者的等

``wait(handle, until=None, *, watches=(), done_within=None, longest_quiet=None, on=None) -> Wakeup``
   观察 ``handle``（任何 Hypermorph 对象句柄，本地或远程），直到下面之一先发生；前四样的规矩就是 Hypermorph 的 ``wait``（那里两个预估叫 ``timeout``、
   ``silence``，到点的原因叫 ``timeout``），这里两个预估没写时各 10 秒，并把结果交成 ``Wakeup``，原因在 ``Wakeup.reason``：

   * ``reached``：``until(state)`` 为真。第一帧（此刻的状态）先查一次，所以已经发生的事立即返回；对象结束前的
     最终状态也先查。
   * ``ended``：对象结束（例如 kernel 被回收），``state`` 是它的最终状态。
   * ``quiet``：连续 ``longest_quiet`` 秒里，看的那一部分（``on``）没有变；省略 ``on`` 时是没有新版本。第一帧不算变化，
     静默从开始等与最近一次变化中较晚的一刻算起。
   * ``overdue``：从开始等算起过了 ``done_within`` 秒，等的事还没成立。两个闹钟同时到，报告 ``quiet``。
   * ``called``：有话到了（:ref:`有话到了：第三个先回来的条件`）。``handle`` 是一台 kernel（状态里有 ``heard``），``notices`` 或 ``mailbox`` 里有没读过又
     ``wakes`` 的一句，而等的事还没成立。第一帧也查，开始等以前就到了的也算；``status`` 是 ``starting``、``restarting`` 时不算，等它离开这两样。
     看见它以后再等那件事至多一秒，不超过 ``done_within`` 剩下的：这之间成立了是 ``reached``，对象结束了是 ``ended``（没等到再看一次就不在了的，
     ``state`` 是看见它那一刻的），都没有才是 ``called``。看见它那一刻没读过的话留在 ``Wakeup.calls`` 里。它不算动静，不重拨静默。

   写了的 ``longest_quiet`` 不小于 ``done_within``（生效值）时，这一次不因安静醒来，到点只有 ``overdue``：写的人说的是这件活
   中途不出声。没写的 10 秒照旧听。

   ``on`` 是状态的投影，与 ``until`` 收到同一个只读视图，结果与上一次 ``!=`` 才算变化；它只管什么算动静，
   ``until`` 照旧读整个状态。``done_within`` 与 ``longest_quiet`` 必须是正数；写了 ``timeout`` 时 ``TypeError``，说这里写 ``done_within``；别的不认的参数照 Python 的样子 ``TypeError``。离开（取消这次等待）只结束观察，被观察的东西
   照常运行。

   不给 ``until`` 时，``handle`` 是一个 kernel，等的是它：

   * 不点名监视（``Continuing``）：``status`` 是 ``starting`` 或 ``restarting`` 时，先等它离开这两样（``idle``、``failed``、``dead``
     都算）；离开以后的第一帧上定下等什么，之后不变。主壳上有在跑的格子：记下那一格的票号，等它结束（``cell_finished``，
     槽位被后来的格子占了也算），``on`` 是 ``cell_part`` 加 ``status``。主壳空着：等 ``left_waiting`` 选出的监视，同点名
     （任何一个不在运行时 ``reached``，``on`` 是它们的 ``watch_part``）。``left_waiting`` 选的是还在跑、``kind`` 不是
     ``service``、没有 ``cancelling`` 的监视里，``ticket`` 是最近一格的，加上 ``overdue`` 的（约定时刻 ``remind`` 已到），再加上
     ``undelivered`` 的（``ok`` 或 ``error``、没有 ``delivered``，不论 ``kind`` 与是哪一格登记的）：有它就当场 ``reached``；
     这样选出来是空的，就是还在跑、不是服务、没有 ``cancelling`` 的全部。什么都没选出来时 ``reached``。交回的 ``Wakeup.watches`` 是选出的名字，
     ``Wakeup.picked`` 为真。
   * 点名监视（``watches``）：点名的任何一个已经登记、不在运行时 ``reached``；某个名字下没有监视（还没有登记，或已经
     退场）、主壳上又没有在跑的格子时也 ``reached``，没有可等的。``on`` 是点名的每个 ``watch_part``；交回的 ``Wakeup.watches`` 是这几个名字，那一页
     为它们各画一行。

   ``until`` 与 ``watches`` 一起给时 ``ValueError``：唤醒条件只在一处说。那一页画槽位上此刻的那一格，照它交的时候说的
   ``full_output`` 交付；``wait`` 不带这个说法。

   醒来以后，那一页画了结局的监视（``Wakeup.endings``），调 ``delivered(names)`` 记下送到了；``ended`` 时不调。
   那一页画了环境的话，带上 ``heard``（``Wakeup.heard``：画到第几句）。
   那一页画了最近一格、而它的 ``owed`` 不是该记着的那样（``Wakeup.turned``）时也说一声：还在跑，调 ``left(ticket, heard)``；
   跑完了，随 ``delivered`` 带上 ``cell=ticket``。三样都没有时什么都不调。

``cell(handle, source, *, full_output=False, watches=(), done_within=None, longest_quiet=None) -> Wakeup``
   读 ``source`` 的格子头（见“格子头”），``submit(source, full_output, done_within, longest_quiet)``（两个预估是这一次实际用的闹钟：
   写了的是写的，没写的是 10 秒），再 ``wait`` 到下面的条件之一：

   * 这一格以 ``error``、``aborted``、``lost`` 结束；
   * 这一格要等的监视里任何一个不在运行。要等的：点名了（参数 ``watches`` 或格子头的 ``--watch``）是点名的那几个，
     没有点名是这一格登记的全部普通监视（``ticket`` 是这一格、``kind`` 是 ``plain`` 的那些），每一刻照状态现找；
   * 这一格结束（或槽位已经被后来的格子占了），而它没有要等的监视，或点名的某个监视它没有登记（``watches`` 里没有
     这个名字，或名字下那一个的 ``ticket`` 不是这一格）。

   ``on`` 是这一格的槽位与输出，加上它要等的每个监视（``cell_part`` 与 ``watch_part``）：别的监视、环境在说话都不算动静。
   交回的 ``Wakeup.watches`` 是醒来那一刻它要等的那几个名字，那一页为它们各画一段。
   那一页画了结局的监视（``Wakeup.endings``：由这一格登记、画了结局的，与以信送的），交回之前最后一步调 ``delivered(names)``
   记下送到了，在取回被覆盖的那一格之后：送到就是交回这一页；``ended`` 时不调。
   画的最近一格照 ``wait`` 同样说一声。等待被取消时，不随这次取消中断地调 ``left(ticket, 0)``，至多等一秒，再把取消抛出。
   ``done_within``、``longest_quiet``、``watches`` 给了就用给的，没给的（None、空的 ``watches``）取格子头的 ``--done-within``、``--longest-quiet``、
   ``--watch``，各取各的；闹钟格子头也没说时各 10 秒。``full_output`` 与 ``--full-output`` 哪一处说了都算。格子头写错、
   ``--kernel`` 指的是另一台时 ``ValueError``，什么都不交，给没给参数都一样。kernel 不能交格子时，守卫的
   ``CommandUnavailableError`` 原样抛出。

   醒来时槽位已经被后来的格子占了（观察跳过了这一格结束的那几版，或者这一格早已结束、还在等它登记的监视），不论为什么醒（``ended`` 除外），就凭票号调
   ``history(ticket=…)`` 取回这一格，交回的 ``Wakeup`` 带着它（``entry``），那一页画它，连同它自己的环境的话（见“醒来那一页”）。
   取回的这一格输出还没写下（``output`` 为 None）时，在剩下的时限（``done_within`` 减去已经等了的）里每 0.05 秒再取
   一次，直到写下；时限用完仍没写下，交回的 ``entry`` 照样带着它。

``look(handle, source, *, full_output=False, done_within=None, longest_quiet=None) -> Wakeup``
   读格子头，``look(source, full_output)``，再 ``wait`` 到这一眼看完，``on=glance_part``；闹钟与格子头的规矩同
   ``cell``，格子头写了 ``--watch`` 时 ``ValueError``。不能看时，守卫的 ``CommandUnavailableError`` 原样抛出。有话到了也不先回来，没有 ``called``。醒来的
   那一页画的是这一眼，没有环境的话，也不算读过它们。

唤醒条件：

在唤醒条件里读状态上的输出（``output``、``glance_output``、监视的 ``output``）用 ``as_text(output) -> str``：把一串分段
派生成终端的原文，与 ``Wakeup.output`` 同一条规则。直接写 ``"done" in state["output"]`` 查的是一个列表，永远不成立。

* ``is_idle(state)``：kernel 空闲。
* ``cell_finished(ticket)``：这一格结束了，或者槽位已经被后来的格子占用（kernel 一次只执行一格，后来的格子能交进来，
  这一格必然已经结束）。
* ``cell_settled(ticket, watches)``：``cell`` 用的那一条，规则见上。
* ``watch_finished(name)``：这个名字的监视已经登记过，而且不在运行。
* ``glance_finished(ticket)``：这一眼看完了，或者槽位已经被后来的一眼占用。

看的那一部分（交给 ``on``）：

* ``cell_part(state)``：最近一格的槽位（票号、状态、错误）与它的输出。
* ``watch_part(name)``：这个名字的监视（状态、输出、错误）。
* ``glance_part(state)``：最近一眼的槽位与它的输出。

环境的话里没读过的与叫人的，也是状态的纯函数（``loommux/observer/conditions.py`` 的 ``unheard``、``calling``）：``number`` 大于 ``heard`` 的，``notices`` 在前、
``mailbox`` 在后；其中有 ``wakes`` 的、kernel 又不在启动或重启，就是在叫人。状态里没有 ``heard`` 的不是 kernel，当作没有话。

``Wakeup`` 有 ``reason``、``state``（醒来时看到的状态字典）、``calls``（被话叫醒的那一刻没读过的话，照状态里的先后；不是被话叫醒的为空）、``ticket``（``cell``、``look`` 等的那张票；``wait`` 交回的
为 None）、``watches``（``cell`` 点名的监视）、``entry``（``cell`` 取回的那一格，没有取或取不回时为 None）、``done_within`` 与 ``longest_quiet``（这次等待的两个预估，秒，生效值；闹钟先响时画是哪一个
用）、``written``（写的人说了哪几个：``"done_within"``、``"longest_quiet"``；没写的是默认的 10 秒）与 ``at``（醒来那一刻，带时区；还在跑的耗时算到它）；``overtaken_by`` 是醒来时占着槽位的后来那一格的票号
（自己那一格还在槽位上时为 None）。``parts`` 是这一页画的那一格原样的一串分段（``state["output"]`` 或 ``glance_output``，
不受上界）；被覆盖时是取回的那一格的输出（还没写下或取不回时为空列表）。``output`` 是它终端的原文（``as_text(parts)``，
带着转义码，图处是占位符）。``notices`` 是这一页画出的环境的话的文字（见“醒来那一页”），``heard`` 是其中最大的号，不比状态里的 ``heard`` 大时为 0。
``turned`` 是画了的最近一格与守护者该改记的：``(票号, "left")`` 是它还在跑、还没记着欠一页，``(票号, "read")`` 是它跑完了、还记着欠一页，别的时候为 None。
``endings`` 是这一页画出了结局、还没有 ``delivered`` 的监视：
点名画出的（``ok``、``error``，``ticket`` 不为 None 时只算这一格登记的），在前；以信送的（见“醒来那一页”的信），在后；一眼的那一页
为空。``blocks()`` 交回按块的那一页（见“醒来那一页”）。
在 IPython 里的显示见“醒来那一页”。


## 格子头

.. code-block:: text

   %%loommux [--kernel KERNEL] [--full-output] [--done-within SECONDS] [--longest-quiet SECONDS] [--watch NAME]...

* 写在格子的第一行，一格只有一个；``SECONDS`` 是正数；``--watch`` 可以写几次，``NAME`` 是监视的名字。选项不缩写，
  不收位置参数；语法不对时报出哪里不对。
* ``--kernel KERNEL`` 说这一格交给哪个 kernel，写它的号，组里的写完整的号，例如 ``7/2``；写的不是号就是语法不对，说出号怎样写。
  别处已经指了名（IPython 的句柄、路由的路径、命令行的 ``KERNEL``、对象命令所在的 kernel）时只核对：是同一台照常，不是就拒，原因是“``--kernel`` 写的是 X，
  ……是 Y：两处指的不是同一台”。MCP 门照它挑 kernel（见“MCP 门”）。
* 语法只在 ``loommux/contract/header.py`` 一处，几个读者都用它：``submit``、``look`` 读 ``--full-output``、核对 ``--kernel``，``submit`` 还读两个预估；kernel 里的
  ``loommux.in_kernel.header`` 化掉它；``cell``、``look`` 读 ``--done-within``、``--longest-quiet``、``--watch``；命令行的 ``cell``、``look``、
  ``wait`` 把自己收到的选项交给它（见“命令行”）。每个选项的说明也写在这里的解析器上，命令行的帮助读它。
* 按读者收选项：``look`` 不认 ``--watch``，命令行的 ``wait`` 不认 ``--full-output``；写了就是语法不对。
* 原文连同格子头交给 kernel、进这一生的历史（``history`` 的 ``source``、``Out`` 对应的那一格的输入都带着它）；
  ``In[n]`` 里它是一个空行。

## 醒来那一页

``Wakeup`` 的 ``repr`` 是终端那一页（门上的路由与命令行交回的就是它）：

.. code-block:: text

   Out[3] · 1.2 s:
   这一格看得见的输出，整段，原样
   watch test · 30.1 s:
   这个监视看得见的输出，整段，原样
   <notice>
   环境的一句话
   </notice>

一格、一眼、一个监视各占一段。每段的第一行是它的全部元信息，各项以 `` · `` 隔开；下面有输出时以 ``:`` 结束，紧接着是
输出，原样，不缩进、不加前缀。正常的不写：成功不写状态，kernel 空闲不写。

输出里的图（:ref:`取：各扇门各取所需`）：

* 终端那一页：每张图写成它的占位符（``text/plain``，没有时 ``<MIME>``），与 ``Wakeup.output`` 一样；剥字对这一段派生出的
  整串做一次。
* 按块的那一页（``blocks() -> list[str | Picture]``）：同一页，只在模态切换处分块。连续的行合成一个文字块（每块各自剥字），
  每张图自成一块 ``Picture(mime, data, alt)``：``mime`` 按 PNG、JPEG、WebP、GIF 的先后挑 bundle 里的第一种，``data`` 是那一种的
  base64 原样，``alt`` 是它的占位符（不带换行）。第一行的元信息并进第一个文字块，第一块是图时它自成一块；``<notice>``
  信封并进最后一个文字块，最后一块是图时它自成一块。不出空的文字块；没有图时只有一块，就是终端那一页。
* 在 IPython 里显示 ``Wakeup``（``_ipython_display_``）：照块依次发出展示，文字块是 ``{"text/plain": 块}``，图是
  ``{mime: data, "text/plain": alt}``，都以 ``raw=True``。

* 坐标：一格写 ``Out[<格子号>]``；还没有格子号（排队、没有执行）时写票号；一眼写 ``看一眼``；监视写 ``watch <名字>``。句子里说交进去的那一格
  （拒收的 ``busy_with``、取回那一页的“之后 In [4] 已交进来”、信 ``↩ In [12] …``）写 ``In [<格子号>]``。
* 耗时：结束了的是 ``finished`` 减 ``started``，还在跑的是 ``Wakeup.at`` 减 ``started``，都再减去 ``asleep``，不到 0 算 0；不到一秒写整数毫秒（``12 ms``），
  一秒以上写一位小数的秒（``47.3 s``），不换算成分钟。没有开始时刻的（排队、没有执行）不写这一项。
* 第一行按状态（一格与一眼）：

  .. list-table::
     :header-rows: 1
     :widths: 22 78

     * - 状态
       - 第一行
     * - ``ok``
       - ``Out[3] · 1.2 s:``
     * - ``error``
       - ``Out[3] · 0.8 s:``，下面是输出，回溯在其中；输出被换成提示语时 ``Out[3] · 0.8 s · ZeroDivisionError: division by zero:``
         （错误是 ``Cell.error``；中断时是 ``KeyboardInterrupt`` 或 ``CancelledError``）
     * - ``running``，因到点醒来
       - ``Out[3] · 10.0 s · 还在跑 · 等满 10 s · 接着等用 wait:``，秒数是这次等待的 ``done_within``，下面是最后几行
     * - ``running``，因静默醒来
       - ``Out[3] · 47.3 s · 还在跑 · 安静过了预计的 35 s · 接着等用 wait:``，秒数是这次等待写下的 ``longest_quiet``（没写时是 ``10 s 没有新输出``），下面是最后几行
     * - ``running``，因有话到了醒来
       - ``Out[3] · 1.6 s · 还在跑 · 有话到了 · 接着等用 wait:``，下面是最后几行，话在末尾的信封里
     * - ``queued``
       - ``cell-7 · 排队，还没开始执行 · 接着等用 wait``；先回来时同上，下一步之前加是哪个闹钟或有话到了（写法见下）
     * - ``aborted``
       - ``cell-7 · 没有执行，kernel 中止了它``
     * - ``lost``
       - ``Out[3] · 12.4 s · 丢了：<原因>:``，原因是 kernel 的 ``error``（进程退出时，例如 ``进程自己退出了，退出码 3``），
         kernel 在回收时写 ``kernel 被回收``，别的时候写 ``kernel 重启了``；还没开始就丢了时坐标写票号，不写耗时

  闹钟先响（醒来的原因是 ``overdue`` 或 ``quiet``）时，每一段还没着落的（排队或还在跑的一格、一眼与监视，``kernel 还在启动``、
  ``kernel 还在重启`` 那一行）在状态之后加一项说是哪一个：``overdue`` 写 ``等满 <done_within> s``，``quiet`` 写 ``<longest_quiet> s 没有新输出``；
  那个预估是写的（``Wakeup.written`` 里有它）时，``overdue`` 写 ``过了预计的 <done_within> s``，``quiet`` 写 ``安静过了预计的 <longest_quiet> s``；
  只写了 ``done_within``、因没写的安静醒来时，``quiet`` 那一项之后再加一项 ``longest_quiet 没写``。
  秒数照 ``:g`` 写（``10``、``0.5``）。醒来的原因是 ``called`` 时，同一处写 ``有话到了``。原因是 ``reached``、``ended`` 时没有这一项；已经结束的段上也没有。
  这一次等的那件事在这一次等待里做成了（状态 ``ok``，``finished`` 不早于等待开始的 ``Wakeup.since``）、``done_within`` 是写的、耗时不到它的三分之一又差出 10 秒以上时，耗时之后加两项 ``预计 <done_within> s · 估大了 <K> 倍``
  （K 是预估除以耗时取整；那一格登记或交出去的监视还有在跑的、不是服务时不加：工作还没做完）：等的是这一格（不等监视的 ``cell``、``wait`` 主壳）就加在这一格上，``look`` 加在这一眼上，等的是监视就加在每个结束了的
  监视那一段上。只是那一次观察的项，同闹钟那一项：历史里重画的那一页不带它。
  `` · 接着等用 wait`` 接在占着主壳、还没跑完的那一格上，不论是等到了还是先回来的，排在闹钟那一项之后（:ref:`主壳还被占着：两处都说下一步`）；
  只画监视的那一页上，因 ``called`` 醒来时，也接在每个还在跑的监视上。一眼没看完时没有这一项，别的时候监视也没有。对象已经结束（醒来的原因是 ``ended``，kernel 被回收）时不写：那一格不会再跑完，
  ``wait`` 也没有可等的；第一行末尾改加一项 `` · kernel 已被回收``（``Out[3] · 2.0 s · 还在跑 · kernel 已被回收:``）；第一行已经说了回收
  （丢了的原因、``kernel 正在回收``）时不再加：看的是状态，不是第一行的字（监视名里可能就有“回收”两个字）。
* 被覆盖、从历史取回的那一格：照它还在槽位上时画，第一行末尾再加一项，``Out[3] · 1.2 s · 之后 In [4] 已交进来:``，后来那一格
  还没有格子号时写它的票号；输出还没写下时那一行说 ``输出还没写进历史``，下面不画输出；取不回时是一行
  ``cell-7 · 已被 <后来那一格> 覆盖，不在这一生的历史里，取不回``。环境的话画它自己的；``📬``、``⏰`` 与巡检不画，它们在后来那一格的那一页上。
* 按票号等的那一格（``cell``）或那一眼（``look``）醒来时槽位是空的：只有重启完成会清空槽位，它随上一生丢了，一行
  ``cell-7 · 丢了：kernel 重启了``（一眼写它的票号 ``look-2``）。读得慢的读者可能跳过按下重启时记 ``lost`` 的那一版，
  所以这一页不靠看到那一版。
* 监视（``cell`` 点名的、``wait`` 点名的）各一段，第一行 ``watch <名字> · <耗时>``，接着按状态：成功不写；出错同一格的
  规则（回溯在它的输出里，输出被换成提示语时才写错误）；
  ``cancelled`` 写 ``被取消``；``running`` 写 ``还在跑``（闹钟先响时同上加是哪一个），下面是最后几行；``lost`` 写
  ``丢了：<原因>``。``cell`` 点名而这一格没有登记它时写 ``watch <名字> · 这一格没有登记它``；``wait`` 点名而名字下没有
  监视时写 ``watch <名字> · 没有这个监视：还没有登记，或已经退场``；这两种下面不画输出，也不算这一页画了它（信与 ⏰ 照旧）。
* ``cell`` 的那一页先画这一格，再画点名的监视；``wait`` 点名监视时只画监视；``look`` 的那一页只画这一眼。
* 不点名的 ``wait`` 替读的人挑了监视（``picked``）时，同点名只画监视，再写一行 ``还在跑、这一次没等：<名字>、… · 要等它们就点名（--watch）``，
  列的是还在跑、不是服务、没有 ``cancelling`` 而这一次没选的；没有这样的不写。
* ``wait`` 等主壳而主壳上没有格子时，那一页是一行 kernel 此刻的样子：``kernel 空闲，这一生还没交过格子``、
  ``kernel 没能启动：<原因>``、``kernel 进程已退出：<原因>``；闹钟先响时 ``kernel 还在启动 · 等满 10 s``、``kernel 还在重启 · 等满 10 s``（静默先响时同上）。
* 输出照交付规则：

  * 还在跑（``queued``、``running``）：最后 5 行，每行至多 200 字，那是进度。
  * 结束了：终端那一页看得见的字（占位符也算）在 8,192 个 ``o200k_base`` token 以内（``encode_ordinary``），或交的时候说了
    ``full_output``，整段（连字带图）；否则这一段整段换成提示语（下），图也在被换掉的那一段里。图不计入上界。
  * 换成提示语的一格，它登记或交出去的监视还有在跑的、不是服务、没有 ``cancelling`` 时，提示语之后加一行 ``它交出去的还在跑，最后几行是进度：``，
    再加看得见的字的最后 5 行，每行至多 200 字。
  * 还在跑的进度读的是终端那一页，图处是占位符。

* 看得见的字：转义序列（CSI、OSC 与其余 ESC 开头的）与除换行、制表、回车以外的控制字符丢掉；一行里回车之后写下的
  字盖掉这一行原来的，回车之后没写字就保留原来的；末尾没到齐的半截转义丢掉。规则与页面画终端输出相同，也是
  ``Out[n]`` 的规则。
* 提示语，``<行数>``、``<字数>``、``<大小>`` 是看得见的字的（大小是 UTF-8 字节，写成 ``404 KiB`` 这样）。这一段有图时，第一行
  的大小后面多 ``，<张数> 张图``，“要完整读”写成“要完整读（连字带图）”，另有下面写明的那一句：

  * 一格：

    .. code-block:: text

       输出已省略：<行数> 行，<字数> 字，<大小>；超过 8,192 token 的上限。
       原文都在 Out[<格子号>] 里，不用重跑这一格。
       如果这一次就要完整读：交一格，第一行写 %%loommux --full-output，下面 print(Out[<格子号>])。
       如果不确定要不要全读：先交一格用 Python 找位置，例如 Out[<格子号>].splitlines()[-40:]、[l for l in Out[<格子号>].splitlines() if "Error" in l]，再读需要的那一段。
       如果事先就知道要完整读：交格子时第一行写 %%loommux --full-output。

    有图时在第三行之后多一行 ``图在 Out.raw(<格子号>) 里，照先后与字排在一起；在一格里把要看的那一张作为最后一个表达式，它就再显示一次。``
    没有格子号的一格（还没开始执行）第二行是 ``这一格不在这一生的历史里：原文在 kernel 对象的 output 上（Wakeup.output），下一格会覆盖它。``，
    有图时接着一行 ``图在 kernel 对象的 output 上（Wakeup.parts），照先后与字排在一起。``，最后一行是“如果事先就知道要完整读”那一句。

  * 一眼：

    .. code-block:: text

       输出已省略：<行数> 行，<字数> 字，<大小>；超过 8,192 token 的上限。
       如果要完整读：再看一眼，第一行写 %%loommux --full-output。
       如果不确定要不要全读：在这一眼的代码里只取需要的那一段，切片、搜索用 Python。

  * 一个监视：

    .. code-block:: text

       输出已省略：<行数> 行，<字数> 字，<大小>；超过 8,192 token 的上限。
       原文都在 await watches["<名字>"].output() 里，不用重新登记。
       再交一格它就退场、读不到了，所以读它走看一眼；结局也在登记它的人手里（start 交回的 Watch 的 result）。
       如果这一次就要完整读：看一眼，第一行写 %%loommux --full-output，下面 print(await watches["<名字>"].output())。
       如果不确定要不要全读：先在看一眼里用 Python 找位置，例如 (await watches["<名字>"].output()).splitlines()[-40:]，再读需要的那一段。
       如果事先就知道要完整读：登记时写 watches.start("<名字>", …, full_output=True)。

    有图时 ``print(…)`` 那一行的后面多“（图处是占位符）”。

* 环境的话：这一页有话可画时，最后是 ``<notice>`` 一行、每条一段（报告是多行的）、``</notice>`` 一行。画的是没读过的（``number`` 大于 ``heard``）：
  ``notices`` 里的在前，``mailbox`` 里的在后；画最近一格的、只画监视的、说 kernel 此刻怎样的那一页都画。``Wakeup.calls`` 里已经被别人读过的（``number`` 不大于
  ``heard``）也画，在最前面：几位同时等着一台，各在自己的页上见到叫醒他的那几句。画取回的那一格的那一页画它自己的全部，``calls`` 不空时再接上这两样。
  同一个 ``number`` 只画一次。一眼的那一页不画。
* 本子（:ref:`约定与安灯：活过了等待的监视`）也在这个信封里，排在环境的话之后：

  * 信：``belongs`` 是这一格、自己结束（``ok``、``error``）、没有 ``delivered``、这一页也没画的监视，各画它结束时的那一段，第一行
    前加 ``📬 ``。只在画最近一格的那一页上有。画了它的那一页醒来以后报 ``delivered``，同一格再醒来不再送。
  * ⏰：还在跑、不是服务、没有 ``cancelling``、``remind`` 不晚于 ``Wakeup.at``、这一页没画、也不是这一页那一格登记或改约的监视，各画一段：
    ``⏰ watch <名字> · <耗时> · 待处理:``，下面是最后几行（同还在跑的那一段）。最近一格的那一页与 ``wait`` 点名监视的那一页上都有；
    一眼的那一页、画取回的那一格的那一页没有。
  * 巡检：这一页的格子号是 20 的倍数时，一行 ``· 服务｜watch <名字> 跑了 <耗时> · …``，列出还在跑的服务；没有时不写。

  信封里没有任何一样时不画信封。

* 没读过的话跟到下一格：``submit`` 时，最近一格的 ``notices`` 里没读过又 ``wakes`` 的，接到 ``mailbox`` 最前面，号不变，随后照常成为新一格的 ``notices``。
* 没看过就过去了的一格（:ref:`没看过就过去了的一格`）：``submit`` 时最近一格 ``owed``，接上的是它的 ``notices`` 里没读过的全部，不论 ``wakes``，
  前面再加一句说明，``wakes`` 是 False。说明是下面之一，有接上的话时末尾再加
  ``。它那一页上还有这些话：``：

  .. code-block:: text

     ↩ In [12] 跑完了，你还没看过：输出在 Out[12]
     ↩ In [12] 出错了，你还没看过：输出在 Out[12]
     ↩ In [12] 被中断了，你还没看过：输出在 Out[12]
     ↩ In [12] 没跑完就随上一生丢了，那一页你没有看到
     ↩ cell-12 没有执行，kernel 中止了它，那一页你没有看到

  被 ``interrupt`` 过的与丢了的，没有要接上的话时什么都不加。重启完成时照同样两条规矩加进 ``mailbox``，再清空 ``notices``。接上的话算进各自
  说话者在新一格的上界，说明不算。

## 环境的话的上界

* 一个说话者在一格里说的话，看得见的字合起来至多 ``budget`` 个 token：登记时给的（约定的 metadata 里的 ``budget``），
  没给时 8,192。
* 说话者按 ``speaker`` 认；没有 ``speaker`` 时按 ``spoke`` 的最后一行（说话处最里面那一帧）认；两样都没有的，都算
  同一个没有登记、认不出地方的说话者。
* 一个说话者的话分两种，``wakes`` 的与不 ``wakes`` 的，各算各的 ``budget`` 个 token：一种越过上界，另一种照样留着。
* 越过上界的那一句到来时，这个说话者在这一格留下的那一种话从 ``notices`` 里拿掉，换成一条报告，放在其中第一句原来的位置；
  它在这一格之后再说的这一种不留，报告里的数跟着长。报告是一句新的话：``number`` 是越线那一句的，数再长也不变；``wakes`` 同它替的那几句。报告是这样的，
  另一种写“叫醒人的话”：

  .. code-block:: text

     ⚠ 环境的话越过上界：「训练进度」在这一格说了 9,012 token 不叫醒人的话，上界 8,192（登记时给的）；这些话没有留下。
     说话的地方：
       File "/home/t103o/workbench/.aktant/vitals/vitals/_vitals.py", line 314, in _say
       File "/home/t103o/workbench/.aktant/vitals/vitals/_vitals.py", line 196, in _see_machine
     登记的地方：
       File "/home/t103o/work/train.py", line 12, in <module>

  没登记的写“没有登记的说话者”、上界后写“（默认）”，没有“登记的地方”一段；``spoke`` 为空时“说话的地方”写“不知道”。
* 说话的地方取自 ``loommux.in_kernel.sideband`` 补上的调用栈：去掉文件在 IPython、ipykernel、traitlets、zmq、tornado、
  jupyter_client、asyncio、threading 与 loommux 包里的帧，以及 ``<frozen …>`` 的帧，留最里面的至多 6 帧。``speaker()`` 记登记的地方用同一条规则。
* 数 token 的规则同醒来那一页：看得见的字、``o200k_base``。


## 门

.. code-block:: python

   loommux.create_app(runtime, *, browser=BROWSER, mcp=None) -> fastapi.FastAPI

装配一个地址（``loommux/door/app.py``）：

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - 路径
     - 内容
   * - ``/objects``、``/object/…``、``/commands`` 等
     - Hypermorph 的对象协议，原样；读到的状态里是原文
   * - ``/inspector``
     - Hypermorph 的检查器
   * - ``/``、``/assets``
     - loommux 的页面（``browser`` 目录里的构建产物）；目录不存在时不挂
   * - ``POST /kernels/{kernel}/cell``
     - 交一格并等，交回醒来那一页
   * - ``POST /kernels/{kernel}/look``
     - 看一眼并等，交回醒来那一页
   * - ``POST /kernels/{kernel}/wait``
     - 接着等主壳此刻的这一格或点名的监视，交回醒来那一页
   * - ``GET /kernels/{kernel}/cells/{number}/page``
     - 这一生第 ``number`` 格的那一页，按块
   * - ``POST /kernels/{kernel}/attend``
     - 按住：连接开着，这个 kernel 所在的一家就算有人在（见“对象 ``presence``”）
   * - ``/mcp/``
     - MCP 门（给了 ``mcp`` 时才挂；见“MCP 门”）

三条路由的请求体是 JSON，字段与同名函数的参数一一对应：

* ``cell``：``source``（必填）、``full_output``（默认 ``false``）、``watches``（名字的列表，默认空）、``done_within``、
  ``longest_quiet``（秒，省略时取格子头，格子头也没说时各 10 秒）。
* ``look``：``source``、``full_output``、``done_within``、``longest_quiet``。
* ``wait``：``watches``（默认空：接着等，见“观察者的等”）、``done_within``、``longest_quiet``（省略时各 10 秒）。

回答：

* ``200``，``text/plain; charset=utf-8``：醒来那一页，与 IPython 里 ``repr(await loommux.cell(...))`` 逐字相同（终端那一页，
  图处是占位符）。
* ``404``：没有这个号的 kernel（``没有号为 9 的 kernel``），或写的不是号（``'build' 不是 kernel 的号：……``）。``{kernel}``
  收下整段号，组里的写 ``/kernels/7/1/cell``。
* ``409``：kernel 此刻不能交（守卫的原因，例如正在执行另一格），正文是原因。
* ``422``：请求体不对，或格子头的语法不对、格子头的 ``--kernel`` 指的不是路径里的这一台（``ValueError``
  的原话）。这时什么都不交。

交回一页时，响应头还写着这一页是哪一格的、为什么醒（``404``、``409``、``422`` 交回的是一句原因，没有页，也就不带）：

* ``Loommux-Slot``：``cell`` 或 ``look``。
* ``Loommux-Ticket``：那一格的票号，例如 ``cell-3``。接着等主壳的那一页、一眼的那一页没有这一项（一眼不进历史，
  票号在它自己的那边）。
* ``Loommux-Reason``：为什么醒：``reached`` 等到了，``quiet`` 静默了提前回来，``overdue`` 过了预计还没做完，``called`` 有话到了，``ended``
  kernel 被回收。

连接断了，服务端的那次等待随之取消；已经交出去的格子照常跑。

``GET /kernels/{kernel}/cells/{number}/page`` 的回答：

* ``200``，JSON：``{"blocks": [...], "omitted": false}``。``blocks`` 是按块的那一页（见“醒来那一页”），字块是
  ``{"text": …}``，图片块是 ``{"mime": …, "data": …, "alt": …}``，``data`` 是 base64；``omitted`` 说这一格的输出有没有换成提示语。
  最近一格照槽位此刻的样子画，还在跑的写“还在跑”与最后几行；已经被覆盖的照历史画，第一行同它结束时读到的，不写“取自历史”。监视的各段、``⏰``、``📬`` 与巡检不在里面。
  刚被覆盖、输出还没写进历史的，至多等 2 秒；仍没写下时第一行末尾是 ``输出还没写进历史``。这一格结束以后它起的线程又打印的也在里面，
  Agent 那时没有看到。一格里再执行的一格认不出票号，只有一行 ``Out[2] · 在另一格里执行的，它的输出在那一格里``。不记 ``page.omitted``。
* ``404``：没有这个号的 kernel，写的不是号，或这一生没有这一格。
* ``409``：kernel 此刻翻不了历史，正文是原因。

``POST /kernels/{kernel}/attend`` 没有请求体。回答：

* ``404``：没有这个号的 kernel，或写的不是号（``daemon``、``board``、``presence`` 也是 404），正文是原因。
* ``409``：它正在回收，正文是原因。
* ``200``，``text/event-stream; charset=utf-8``，``Cache-Control: no-cache``，没有 ``Content-Length``：连接开着的整段就是
  一次按住。回应开始时门给它取一个记号，向在场簿投 ``Arrived(号, 记号)``，然后写一条
  ``event: attending``（``data:`` 是一句“按住 KERNEL：……”）。kernel 开始回收或对象结束时写一条 ``event: ended``，``data:``
  是原因（“kernel KERNEL 被回收了，按住随之结束”或“kernel KERNEL 不在了，按住随之结束”），然后结束回应。中间不写心跳。
* 连接断开、``ended`` 写完、或出错，门都在同一处投 ``Left(号, 记号)``；在场簿已经删了那一条、或守护者正在关时不投。


## 命令行

``loommux``（``loommux/cli.py``；``python -m loommux`` 是同一组命令）是一位信使：每次调用一个请求，打守护者的门，
交回门的回答。入口模块只导入标准库、Hypermorph 的一次性运行器（``hypermorph.oneshot.runner``）、``loommux.contract.header``
与 ``loommux.contract.names``；命令树与帮助读随包的两份生成物 ``loommux/oneshot.json``、``loommux/help.json``
（``scripts/export_generated.py`` 写出，``just generated`` 重写，测试核对它们与源码一致）：

.. code-block:: text

   loommux serve [--config DIR] [--announce]
   loommux init [DIR]
   loommux [--url URL] [--caller NAME] daemon {create,refresh-code,set-recycle-when,snapshot,watch} ...
   loommux [--url URL] [--caller NAME] board {select,snapshot,watch} ...
   loommux [--url URL] [--caller NAME] presence {heartbeat,snapshot,watch} ...
   loommux [--url URL] [--caller NAME] kernel KERNEL {submit,look,history,interrupt,set-description,restart,recycle,snapshot,watch} ...
   loommux [--url URL] cell KERNEL [--source TEXT] [--kernel KERNEL] [--full-output] [--done-within S] [--longest-quiet S] [--watch W]...
   loommux [--url URL] look KERNEL [--source TEXT] [--kernel KERNEL] [--full-output] [--done-within S] [--longest-quiet S]
   loommux [--url URL] wait KERNEL [--kernel KERNEL] [--watch W]... [--done-within S] [--longest-quiet S]
   loommux [--url URL] attend KERNEL

* ``serve``：守护进程，参数与含义见“托管”；它不读 ``--url`` 与 ``--caller``。走到它时才导入 ``loommux.serving``，选项与
  帮助由那里的解析器给出。
* ``init``：建配置目录（见“配置目录”），不连服务；帮助是 ``loommux.init`` 的 docstring（随包的 ``help.json``）。
* ``--url``：守护者的地址，默认取环境里的 ``LOOMMUX_URL``；没有时从工作目录往上找最近的 ``.loommux/``，取它 ``config.py``
  的 ``host``、``port``（通配地址换成回环）；再没有是 ``http://127.0.0.1:8811``。那份 ``config.py`` 不成立、或它的 ``port`` 是 0
  时，原因一行写到 stderr，以 1 退出，什么都不连。``--caller``：连接的署名，
  默认取 ``LOOMMUX_KERNEL``，没有时不署名。守护者拉起每一生时写这两个变量（见“kernel 进程”），所以在 kernel 里起的
  命令行连托管它的守护者、署这个 kernel 的号；命令行上写了的以写的为准。
  环境里有 ``LOOMMUX_KERNEL`` 而没有 ``LOOMMUX_URL``（这个 kernel 的守护者没有交出地址）、命令行上又没写 ``--url`` 时，
  不读配置目录，也不退回 ``http://127.0.0.1:8811``：选好命令以后、连任何地址之前，把原因一行写到 stderr，以 1 退出，什么都不连、不交。
  空的环境变量当作没设。帮助不连，也不判它。
* ``daemon``、``board``、``presence``、``kernel KERNEL``：Hypermorph 的一次性终端投影（``OneShotProjection``）从 ``Daemon``、看板、
  在场簿、``Kernel``
  的描述投出的命令组，子命令、参数、帮助、输入写法、stdout（一行 JSON）、诊断与退出码都照 Hypermorph 的“一次性的终端投影”：
  一条命令取一次描述核对契约，再打一次逐命令路由。``watch`` 一直开着看，走到它时才导入完整的客户端。
  ``kernel`` 一组的位置参数 ``KERNEL`` 是 kernel 的号，对象身份就是它。``daemon create --description TEXT`` 把发出的号写在
  stdout 的那一行 JSON 里（``{"value": "7"}``）。``cell``、``look``、``wait``、``attend``、``kernel`` 的 ``KERNEL`` 在本地照号的写法核对，
  写的不是号是用法错（2），什么都不连。
* ``cell``、``look``、``wait``：打门上的 ``POST /kernels/{KERNEL}/cell``、``/look``、``/wait``（见“门”），请求体是选项解析出的
  说法与 ``--source``（不给时从 stdin 读到底），把门交回的那一页原样写到 stdout（与 IPython 里显示的 ``Wakeup`` 逐字相同），
  以 0 退出，不论醒来的原因。``--source`` 以外的选项不由命令声明，原样交给格子头的解析器（见“格子头”）；源码第一行也写了
  格子头、同一个说法两处都说了时，门照同名函数的规矩以请求体为准，也就是以命令行上的选项为准。是哪个 kernel 由 ``KERNEL`` 说，每次说全；选项或源码的格子头
  写了 ``--kernel``，只核对是不是同一台：选项里的在本地核，格子头里的由门核（422）。帮助是同名函数的 docstring（首行是
  短帮助），后面接格子头解析器上各选项的说明。
* 拿不到那一页时，stdout 什么都不写：``KERNEL`` 不是号、选项的语法不对或 ``--kernel`` 不是 ``KERNEL``（本地解析）、源码的格子头不对或
  ``--kernel`` 指的是另一台（门回 422），
  退出码 2，原因一行写到 stderr；没有这个 kernel（404）、守卫拒收（409，例如正在执行另一格），1，门交回的原因写到 stderr；
  连不上、回答没到，1，Ctrl+C 只结束这次观察、不中断 kernel，130，这两样的诊断照一次性投影的合同写成 stderr 一行 JSON；
  在没有地址的 kernel 里没写 ``--url``，1。
* ``attend``：按住门上的 ``POST /kernels/{KERNEL}/attend``（见“门”），常驻。按住开始时把 ``attending`` 的那一句写到 stdout，
  之后一直开着：Ctrl+C 以 130 退出，被杀照进程的规矩；kernel 被回收、守护者断开时把原因一行写到 stderr，以 1 退出。没有这个
  kernel、它正在回收（404、409），门交回的原因写到 stderr，1；连不上，“连不上 URL：原因”一行写到 stderr，1。它用标准库
  读事件流，不导入完整的客户端；帮助是命令自己的说明，离线可读。


## MCP 门

.. code-block:: python

   loommux.McpDoor()

宿主只会说 MCP 的 Agent 经它管自己的 kernel（``loommux/door/mcp/``）。宿主造一个，同一个对象交给两边：
``create_app(runtime, mcp=door)`` 把它挂在 ``/mcp``，客户端连 ``http://HOST:PORT/mcp/``；``daemon(…, mcp=door)`` 进入它的
会话管理（见“托管”）。会话管理进入期间它回答，之外 ``/mcp`` 回 ``503``。``loommux serve`` 总带着它。传输是 MCP 的
Streamable HTTP，会话有状态。服务器的 ``instructions`` 讲几样工具怎样配合。

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - 工具
     - 做什么，交回什么
   * - ``use(kernel=None, create=False, description=None, cwd=None, parent=None)``
     - ``create`` 时写了 ``kernel``：拒收，``申请时不写 kernel：号由守护者发，交回的第一句就是它。申请写 use(create=true,
       description="这台 kernel 在做什么，一行")``；``create`` 时没写 ``description``：拒收，``申请要写这台 kernel 在做什么：……``。
       没有 ``create`` 却给了 ``cwd`` 或 ``parent``（给不给 ``kernel`` 都一样）：拒收，``cwd 与 parent
       只在申请时说：申请写 use(create=true, description="这台 kernel 在做什么，一行")，再加上它们``。没有 ``create``、没写 ``kernel``
       却给了 ``description``：拒收，``只写了描述：申请一台新的写 use(create=true, description="这台 kernel 在做什么，一行")；
       改一台的描述写 use(kernel="7", description="它此后在做什么，一行")（它同时设为这个会话的默认）``。什么都不写：有默认时交回
       ``默认 KERNEL：描述（状态）。……``，
       空一行接开场白，与下面换到它时同一段（不等它启动好）；还没有默认时交回 ``还没有默认：申请一台，
       use(create=true, description="这台 kernel 在做什么，一行")；要开在你的项目里，写上 cwd。``；默认的那一台已经不在了时交回
       ``默认的那一台（KERNEL）已经不在了，先 use``。这三样都不是拒绝。
       ``create`` 时照 ``daemon`` 的 ``create(description, cwd, parent)`` 申请，号由守护者发；写了 ``kernel`` 时取那一台，
       同时写了 ``description`` 就先照它的 ``set_description`` 改（被拒时什么都不改，默认也不换）。
       把它的号设为这个会话的默认；它在启动或重启中时等它启动好，至多 60 秒；交回 ``申请了 KERNEL：描述（状态）。……`` 或
       ``设为默认 KERNEL：描述（状态）。……``，
       空一行接开场白：``Python 3.13.16 · IPython 9.19.1``（``python`` 为 None 时没有这一行）、``解释器    <daemon 的 python>``、
       ``工作目录  <cwd>``，``cwd`` 与 ``start_dir`` 不同时后面接 ``（开在 <start_dir>，重启回到那里）``

       说的是一台 kernel 时（``申请了``、``设为默认``、``默认``），结果的 ``_meta`` 带 ``{"loommux/kernel": KERNEL}``；
       还没有默认、默认已经不在时没有 ``_meta``。只有一个文字块，没有 ``outputSchema`` 与 ``structuredContent``
   * - ``cell(source, kernel=None, done_within=None, longest_quiet=None, full_output=False, watches=[])``、
       ``look(source, kernel=None, done_within=None, longest_quiet=None, full_output=False)``
     - 交给 ``kernel`` 指的那一台，没写时是格子头 ``--kernel`` 指的那一台，都不写时交给会话的默认；其余参数同 ``loommux.cell``、``look`` 的同名参数，
       也是 ``POST /kernels/{kernel}/cell``、``/look`` 的请求体，``source`` 第一行的格子头照样认。照它们交并等，交回醒来那一页，
       照 ``Wakeup.blocks()`` 的块交出：文字块是 ``TextContent``，图是 ``ImageContent``（``data`` 是 base64 原样，``mimeType``
       是挑中的那一种），按先后；没有图时只有一个文字块，与那两条路由交回的逐字相同
   * - ``wait(kernel=None, watches=[], done_within=None, longest_quiet=None)``
     - 照 ``POST /kernels/{kernel}/wait`` 接着等，参数同它的请求体，``kernel`` 不写时是会话的默认；交回醒来那一页，照块交出，同上
   * - ``interrupt(kernel=None)``
     - 按 kernel 对象的同名命令；交回 ``中断了 KERNEL 正在执行的那一格``
   * - ``restart(kernel=None)``
     - 按 kernel 对象的 ``restart``，再照 ``use`` 等新的一生有了结果（至多 60 秒），交回与 ``use`` 同一段，第一句是
       ``重启了 KERNEL：描述（状态）。``，下面是开场白，号在 ``_meta`` 的 ``loommux/kernel``；没能启动时状态带着原因
       （``failed：…``）。到点还在重启时交回 ``KERNEL 还在重启 · 等满 60 s：接着 wait，醒来就能交格子``
   * - ``recycle(kernel=None)``
     - 按 kernel 对象的 ``recycle``（不带 ``seen``），等它与按下那一刻组里的子 kernel 都结束（各至多 60 秒），交回
       ``回收了 KERNEL``，组里有孩子时接 ``（连同 7/1、7/1/1）``；会话的默认是它或它组里的一台时再接
       ``。这个会话的默认没有了：之后先 use``。到点还没结束时交回 ``KERNEL 还在回收 · 等满 60 s``

``cell``、``look``、``wait`` 在工具的 ``_meta`` 里声明 ``anthropic/maxResultSizeChars: 200000``；返回注解是内容块的列表，所以
没有 ``outputSchema`` 与 ``structuredContent``，图的 base64 只交一次。

拒绝交回 ``isError``，内容是一句原因，什么都不交：

* 没有这个 kernel 或写的不是号：与门的 404 同一句；格子头里 ``--kernel`` 写的不是号是格子头不对；守卫拒收、格子头不对、
  ``--kernel`` 指的不是参数 ``kernel`` 那一台：门的 409、422 交回的那一句。
* 没写 kernel、会话也没有默认：``这个会话还没有默认，也没写 kernel：先 use``。
* 默认的那一台已经不在了（回收了）：``默认的那一台（KERNEL）已经不在了，先 use``。号不再发给别人，默认不会落到另一台上。
* ``use`` 设的那一台正在回收：``kernel KERNEL 正在回收，设不成默认``；申请被拒：``daemon`` 的 ``create`` 的原话（没有这个父 kernel、
  描述不合）；改描述被拒：``set_description`` 的原话（描述不合）。

调 ``cell``、``look``、``wait`` 的那条连接断了（或客户端发了 ``notifications/cancelled``），服务端的那次等待随之取消，同“门”的几条路由：已经交出去的格子照常跑，
那一页没有人看过，来信也不算读过。客户端自己不等了、连接还开着又没发取消的，等待照旧，直到它自己醒来。

会话的默认记在 MCP 门里，按请求头 ``Mcp-Session-Id`` 一条，守护者与在场簿都不记它：别的会话、命令行与 IPython 照样用这台
kernel，几个会话把同一台设成默认也一样。一条在这个会话既没有请求在跑、也没有流开着满 30 分钟（MCP 的会话管理丢掉会话的
条件）时删掉；MCP 门每次进入都从空开始。

按住：门在 ASGI 那一层看带 ``Mcp-Session-Id`` 的 ``GET``，回应以 ``200`` 与 ``text/event-stream`` 开始算一条流开，回应结束算合。
这个会话有流开着、又有默认时，MCP 门按住默认的那一台，与 ``POST /kernels/{kernel}/attend`` 同一个动作（向在场簿投
``Arrived``、结束时投 ``Left``，见“门”）；换默认时松开旧的、按住新的，流都合上时松开，那一台开始回收或结束时按住随之结束，
默认的那一台已经不在时不按。流开始的那一刻，门凭请求的对端地址认出对面是本机上的哪个进程，随 ``Arrived`` 报给在场簿；认不出时为
None。格子头写 ``--kernel`` 交给别的 kernel 不按住它。守护者收尾时先结束各个会话与它们的流，
松开全部按住，再收 kernel。


## 收束与所有权

* 守护者拥有它拉起的 kernel 进程、每一生的边界（Linux 上是它的 cgroup）、它们的通信目录与它打开的对象。退出时先收掉全部进程
  （每一生先道别，再收边界，Linux 上写 ``cgroup.kill``；几台同时进行，至多约 4 秒），再结束对象，最后删除通信目录；观察者读到最终状态后正常结束。给了 MCP 门时，收进程之前先结束它的各个
  会话与流，松开全部按住（见“MCP 门”）。
* 守护者来不及收尾就消失时，每一生的守夜人收掉这一生：删掉它的目录，收掉边界里的进程（Linux 上写 ``cgroup.kill``），不道别。
* 观察者拥有自己的观察与等待；取消它们不影响守护者与 kernel。
* kernel 里的变量与环境属于 kernel，随进程结束。这一生的历史属于这一生：重启、回收、守护者退出时删掉；进程自己退出时
  留到重启或回收。要留下，在那之前自己导出。
* 格子与监视起的子进程，中断时由起它的一方收；它们都在这一生的边界里，这一生结束时先有机会自己停下，余下的一起收掉。自己请 systemd 搬走的不在边界里（:ref:`边界 <kernel 的一生：拉起、边界与收尾::边界>`）。
