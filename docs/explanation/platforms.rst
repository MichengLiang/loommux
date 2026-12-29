# 平台：两个方向，各有原文与译本

loommux 照 Linux 的形状设计：一生一个 cgroup，用 pidfd 等进程退出，守夜人在守护者消失时收掉这一生。照着它译到别处时，差异沿两个方向变：
操作系统给的设施（等一个进程退出、读拉起时的环境与工作目录、通信与交管道），随操作系统变；每一生以什么为界、怎样认出它、怎样收掉、守夜人
怎样收，在同一个操作系统里也会不同，而且总是整束一起换。这一篇说碰操作系统的代码住在哪里、两个方向各自怎样从原文译过去、用哪一种边界
由谁说、类型检查怎样守住译本跟上原文，以及 macOS、没有 systemd 用户实例的 Linux 与 Windows 各做到哪里。别的篇写的都是原文：Linux 的
设施，systemd 的 scope。


## 服务于谁

* 改原文的人：读的是只有 Linux 与 scope 的原文，不必去想“这一句在别处会怎样”；改了向操作系统要的那几样，知道哪几份译本要跟着改。
* 写译本、填坑的人：一样差异归哪个方向，在那个方向上照原文的接口一样样译，没有等价的写明不承诺。在这个文件夹里干活的做法见
  :ref:`在 platforms 里干活`。
* 部署 loommux 的人：知道自己的机器该选哪一种边界、它守得住什么、守不住什么；选的那一种在这台机器上开不起来时，在哪里、怎样被告知。
* 在 macOS 上用 loommux 的人：知道它在那里守得住什么、守不住什么。


## 约束

下面每一条都出自实测、源码或小亮定下的意志，推出的形状由它们推出。实测的数字与复现在 loommux#029 与这一篇引的测试里。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - 小亮定下的（2026-12-10）：loommux 主要服务 Linux，一切按 Linux 的形状设计；平台之间的差异集中在一个子包里；原文里不出现在
       原文的环境里永远不成立的“没有……时”；macOS 做完整，Windows 留好位置
     - 原文是 Linux 与 systemd 的 scope，别处是译本；原文不为译本改形状，也不知道有哪些译本
   * - 小亮定下的（2026-12-17）：摩擦来自差异，不来自平台的名字；没有差异的平台不必适配。豆包 2026-12 在一台云沙箱里部署 loommux：
       同是 Linux，1 号进程是 ``dumb-init``，没有 systemd 用户实例的总线，cgroup 只读，它只好改原文的源码退到进程组。同一个操作系统
       交出的可以是另一套控制模型
     - 按差异分，不按名字分。“这是哪个操作系统”只是差异的一个代理，它定得下设施，定不下边界：边界是第二个方向
   * - 差异成束地变：一种边界的拉起、认出、收掉、计量与守夜人总是一起换；设施里等退出、读环境、交管道跟着操作系统一起换。拆成能力
       探测（“没有 ``/proc/self/cgroup`` 就……”“没有 fork 就……”），一份知识就抄成了 N 份，还会造出不会出现的组合
     - 在差异一起变的那个粒度上选：两个方向各选一次，每次选出一整份，不拆成一项项能力
   * - 小亮定下的（2026-12-17）：环境是什么，部署的人最清楚，探测环境本来就是他的事；他没选对时，在入口拒绝
     - 用哪一种边界由部署的人在配置里说；loommux 不探测、不悄悄换，只在入口核对他选的那一种开不开得起来
   * - 实测（2026-12-17，WSL）：没有 systemd 用户实例时，``systemd-run --user --scope`` 当场失败，原话是
       ``Failed to connect to bus: No such file or directory``（``XDG_RUNTIME_DIR`` 指到空目录、去掉 ``DBUS_SESSION_BUS_ADDRESS`` 就能复现）。
       守护者原来照常起来，要到拉起第一台 kernel 才撞上
     - 所选边界的前提在 ``serve`` 绑端口之前核对一次；不成立就不启动，说出原话与别的选择
   * - 实测（2026-12-17）：uv 装的 CPython 3.13.6（python-build-standalone，Clang 20.1.4）没有 ``os.pidfd_open``，3.13.18（Clang 23.1.3）
       有；内核 5.3 起就支持。豆包那台的守护者在第一台 kernel 退出时以 ``AttributeError`` 崩在监督里
     - 是解释器构建的缺陷，升级就消失：定为下限，在同一个入口核对并说出换哪个；不开译本，不在原文里写替身
   * - 实测（2026-12-17，WSL）：macOS 那一份进程组加进程树的边界在 Linux 上原样成立，认得出用新会话逃出进程组的后代；根进程先死时，
       它们过继给最近的 subreaper，认不出了
     - 进程树是一种跨操作系统的边界：守护者那一侧 Linux 与 macOS 共用一份，不承诺的两边相同
   * - 进程号与进程组号会复用：进程被收尸，号就可以发给下一个进程；进程组号在组里没人以后也一样（Linux 只在组里还有成员时不重发它）。
       loommux 自己发的号不复用（kernel 的号、shellwork 的作业号）。复用自然发生要等进程号绕完一整圈；测试里要造，得写
       ``/proc/sys/kernel/ns_last_pid``，它管整个 PID 命名空间怎样发号，所以只在测试自己的进程世界里写（shellwork 的 SW-EXP-081 在用户命名空间里
       这样造；loommux 进程树那一组也在自己的进程世界里跑，见 :ref:`会收进程的代码怎样测`）。
       撞上时误杀的可能是另一台 kernel，没有任何报错
     - 拿进程号或组号去认、去发信号的每一处，都补上一招：带上代数，或占住不放（:ref:`号是身份：被指着时不再发`）。主要靠写下来的规矩守
   * - 代码按“在哪个进程里跑”分包；kernel 有开机预算，kernel 里的代码不带守护者的依赖（psutil 等）（:ref:`代码住在哪里：按进程分包，合同守着方向`）
     - 平台的代码同样按进程切开；守护者与 kernel 各问一次平台，kernel 那一次只牵出标准库。模块照用它的那一处起名（``keeper``、
       ``in_kernel``、``warden``），包方向的合同按名字管住它们
   * - 包根与子包的 ``__init__`` 只是目录，不导入别的模块（:ref:`代码住在哪里：按进程分包，合同守着方向`）
     - 问平台的那两处是两个模块，不在 ``__init__`` 里
   * - 平台与 ``contract`` 同在最底下、互不相识（``pyproject.toml`` 的包方向合同）：平台读不到配置
     - 部署的人选了哪一种，由守护者一侧读出、作为名字交给平台；kernel 一侧经这一生的环境拿到
   * - 每样东西住在哪里由它的职责定（:ref:`各归其位`）：守护者不在时的收尾住在这一生的守夜人，各 kernel 的读数住在看板。职责不随平台变，
       变的是做法
     - 扩展、监督、看板都留在原处；平台只交出操作系统那几行
   * - 中断由 kernel 对象拿着进程号直接发，不经过监督：它只写下最后操作，信号是发出去就收不回的外部副作用（``keeper/kernel_object/kernel.py`` 的
       ``interrupt``，:ref:`中断只打前台`）
     - 向操作系统要的操作按进程号说话，这是 Linux 的说法；别的平台需要别的东西，由那份译本自己记下
   * - 守夜人以 ``python -I -S`` 运行，site-packages 不在路径上（:ref:`守护者不在了，这一生自己收掉`）；精简的容器镜像里常常没有 ``ps``
       （Debian 的 slim 镜像不带 procps）
     - 守夜人的脚本每种边界、每个操作系统一个独立文件，只用标准库，不导入 loommux；Linux 上列进程读 ``/proc``。Windows 上只能用 ctypes，
       用不了 pywin32
   * - basedpyright 1.40.2（实测）：模块可以当 Protocol 的实现；``if``/``elif`` 的 ``sys.platform`` 被当成静态条件，``match`` 不被；
       命令行 ``--pythonplatform Darwin``、``Windows`` 能按那个平台查，漏了接口里的一项当场报出；``executionEnvironments`` 按目录换
       ``pythonPlatform`` 对 typeshed 里按平台写的条件不起作用；不写 ``pythonPlatform`` 时按 ``All`` 查，各平台的接口都当作存在；ABC 漏了
       方法要到实例化时才报；命令行点名的文件落在配置的 ``exclude`` 里也不查（“No source files found”，0 错）
     - 每一份声明成接口的实现，门禁按三个操作系统各跑一遍类型检查：没有 Mac，Linux 上也知道译本跟没跟上。别的操作系统那一遍另写一份
       配置，数一数查了几份
   * - jupyter_client 8.10（读码）：POSIX 上拉起 kernel 时开新会话，进程组号就是 kernel 的进程号，停 kernel 对进程组 SIGKILL；
       Windows 上 ``JPY_PARENT_PID`` 是父进程的句柄，中断走 ``JPY_INTERRUPT_EVENT`` 事件句柄，``close_fds=False``；kernel provisioner 管拉起、
       发信号、杀、等与清理，可它在 POSIX 上发信号偏好 ``killpg``
     - 进程树这一种边界的进程组由 jupyter_client 现成地开好；Windows 的中断与父进程句柄照它的机制
   * - macOS（推断，没有真机）：kqueue 的 ``KQ_FILTER_PROC``、``KQ_NOTE_EXIT`` 能等任意同用户进程退出（psutil 的 ``wait_pid_kqueue`` 就这样等）；
       没有 ``/proc``；``os.environ`` 与 ``posix.environ`` 是同一个字典，ipykernel 改写一个就改写了另一个（Linux 上实测）；``sysctl`` 的
       ``KERN_PROCARGS2`` 读得到进程 exec 时的原始环境；孤儿过继给 1 号进程 launchd，没有 subreaper；Unix 套接字的路径上限是 104 字节
     - macOS 的每一样设施都有能用的等价物；边界只有进程树一种，弱一档
   * - Windows 11（实测）：没有 ZMQ ipc；中断事件只落到 kernel 进程，Python 代码与异步格子一秒内停下，阻塞的 C 调用等它返回才停；venv 的
       ``Scripts\python.exe`` 是启动器，真解释器是它的子进程；挂起拉起、装进作业对象、再恢复，作业里有全部后代，关作业句柄一个不剩；
       kernel 的事件循环是 Proactor，已有唤醒套接字；没有 fork、pidfd、``SIGKILL``、``SIGUSR1``
     - 每一样都有等价的或本来就用不着，可做法与 Linux 差得远：这一次只留口，事实先记下


## 推出的形状

### 两个方向

.. list-table::
   :header-rows: 1
   :widths: 18 42 40

   * - 方向
     - 含哪几样
     - 原文与译本
   * - 操作系统设施
     - 等一个进程退出（只看不收）、中断与杀一个进程、进程此刻的工作目录、连进来的是谁、通信方式、把日志管道交给 kernel、卡住时要栈；
       kernel 里：拉起时的环境、fork 之前的钩子、日志管道的写端、让信号叫醒事件循环；原文要而这台机器上没有的（下限）
     - 原文 ``linux/``；译本 ``macos/``；留口 ``windows/``
   * - 边界
     - 让 kernel 从第一条指令起就在这一生的边界里、就绪以后认出边界、拉起到一半问边界立起来没有、开不起来时那个工具的原话；
       边界本身（收掉、读用量）；kernel 里：核对自己的边界、起守夜人；守夜人的脚本
     - 原文 ``systemd_scope/``（Linux）；译本 ``process_tree/``（Linux 与 macOS）；留口 ``job_object/``（Windows）

一个操作系统有它那一份设施，和它容得下的几种边界：Linux 上是 ``systemd_scope`` 与 ``process_tree``，macOS 上只有 ``process_tree``，
Windows 上只有 ``job_object``。第一种是这个操作系统的原文：配置没写时用它。

一样东西归哪个方向，看它在同一个操作系统里会不会变：随操作系统一起换的是设施；同一个操作系统、换一台机器就可能换掉的是边界。升级就能
消失、或部署的人放得开的（解释器缺 ``os.pidfd_open``，沙箱拦了它）两个方向都不归：它是下限（:ref:`用哪一种边界：部署的人说，serve 核对`）。

### 一个子包，一个进程问一次平台

.. code-block:: text

   loommux/platforms/
       keeper.py         守护者进程向操作系统要的几样：两份接口；本机的设施、这里有的几种边界与按名字选一种
       in_kernel.py      kernel 进程向操作系统要的几样：两份接口；本机的设施与这里有的几种边界在 kernel 里的那一半
       CONTRIBUTING.rst  在这个文件夹里干活的做法
       linux/            设施的原文：keeper.py、in_kernel.py
       macos/            设施的译本：同样两份；与 Linux 一样的几样直接引用原文
       windows/          设施的留口
       systemd_scope/    边界的原文：keeper.py、in_kernel.py 与守夜人 warden.py
       process_tree/     边界的译本：keeper.py 两个操作系统共用；linux/、macos/ 各有自己的 in_kernel.py 与 warden.py
       job_object/       边界的留口：keeper.py、in_kernel.py

全项目只有 ``platforms/keeper.py`` 与 ``platforms/in_kernel.py`` 问 ``sys.platform``，各写一串 ``if``/``elif``：选出本机的设施
（``native``）与这台操作系统容得下的几种边界（守护者一侧 ``enclosures``，kernel 一侧 ``guards``，按名字），末尾 ``here: 接口 = native``
与带着类型的两张表声明它们各是接口的实现。两处而不是一处，因为它们在两个进程里：kernel 那一份只用标准库，守护者那一份可以用 psutil
（:ref:`代码住在哪里：按进程分包，合同守着方向` 的开机预算）。名字照用它的那一处起（``keeper``、``in_kernel``），与代码按进程分包是同一个说法。

守护者与 kernel 里的代码只经这两个模块碰操作系统：``native.interrupt(pid)``、``enclosure.boundary_of(pid)``、``native.launched_environment()``……
它们读起来仍是原文的形状，不知道有哪些译本。

### 接口照 Linux 写，平台只认操作系统

接口是四个 Protocol，两个方向在两个进程里各一个，另有边界交出的那一生的边界（``Boundary``：收掉、读用量）；每一项的说明写原文的意思，译本照这个意思译。每一项都是原来核心代码里碰操作系统的
那几行，搬出来以后原处只剩调用：

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - 守护者一侧，设施（``Keeper``）
     - Linux 的原文
     - 用在
   * - 一个在进程退出时变得可读的描述符；看它退没退出、读它的退出码而不收它
     - pidfd；``waitid`` 带 ``WNOWAIT``
     - 监督发现 kernel 自己退出；拉起到一半就收
   * - 中断与杀一个进程
     - ``SIGINT``、``SIGKILL``，只发给这一个进程
     - kernel 对象的中断、监督出错时
   * - 进程此刻的工作目录
     - 读 ``/proc/<pid>/cwd``
     - 一格结束时
   * - kernel 的通信方式；把日志管道交给 kernel
     - ZMQ 的 ipc；``pass_fds``
     - 拉起
   * - 卡住时打出所有线程的栈
     - ``SIGUSR1`` 交给 faulthandler
     - 守护进程的入口
   * - 原文要而这台机器上没有的
     - pidfd 调不调得通：真开一次自己的 pidfd，再经它发一次信号 0
     - ``serve`` 的入口

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - 守护者一侧，边界（``Enclosure``）
     - systemd 的 scope（原文）
     - 用在
   * - 让 kernel 从第一条指令起就在这一生的边界里
     - argv 前加 ``systemd-run --user --scope``，它进了 scope 再 exec 成 kernel
     - 拉起
   * - 就绪以后认出这一生的边界；拉起到一半就收时，问边界立起来没有
     - 读 ``/proc/<pid>/cgroup``，必须是一个 scope 且不是守护者的
     - 拉起、停下
   * - 边界：道别时请里面的停下、问还剩几个，收掉这一生，读它此刻的用量
     - 照 ``cgroup.procs`` 经 pidfd 发 SIGTERM；写 ``cgroup.kill``；读 ``memory.current``、``memory.stat``、``cpu.stat``
     - 停下与重启、看板
   * - 开不起来时那个边界工具自己的话
     - 用同样的参数再开一次 scope，接住 systemd-run 的原话
     - ``serve`` 的入口；kernel 对象的 ``error``

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - kernel 一侧，设施（``InKernel``）
     - Linux 的原文
     - 用在
   * - 这一生拉起时守护者交来的环境
     - 读 ``/proc/self/environ``
     - 还原 ipykernel 改写的颜色
   * - fork 之前要做的事
     - ``os.register_at_fork``
     - 历史：fork 之前写出 IPython 的输入缓存
   * - 守护者交来的日志管道；等它写得进
     - 环境里的 fd 号；``select``
     - kernel 的日志
   * - 让 SIGINT 叫醒事件循环
     - 一对 socket，一端登记为唤醒描述符，另一端挂在事件循环上读走
     - 唤醒

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - kernel 一侧，边界（``Guard``）
     - systemd 的 scope（原文）
     - 用在
   * - 守护者消失时收掉这一生的守夜人
     - 核对这一生是自己的 scope，pidfd 打开守护者、核对父进程仍是它，拉起 ``warden.py``
     - 守夜人

平台的代码只认操作系统：不导入 anyio、Jupyter 的库、Hypermorph 与 ``contract``，也不写日志。要等的（隔一会儿问一次边界、等描述符变得可读）
由调用方在事件循环上等；要记的由调用方记，平台交回的结果足够它记：守夜人没起来时交回原因，调用方照旧记 ``lifeline.absent``；拉起到一半等不到
边界时交回 None，调用方照旧记 ``kernel.boundary_missing``。部署的人选了哪一种边界，平台也不读：守护者一侧把名字交给 ``enclosure``，kernel
一侧从这一生的环境里取。``platforms`` 因此与 ``contract`` 同在最底下、互不相识。

### 用哪一种边界：部署的人说，serve 核对

用哪一种边界是部署的人的事：他知道这台机器上有没有 systemd 用户实例、cgroup 写不写得进，loommux 猜不准，也不该替他猜。他在
``.loommux/config.py`` 里写 ``boundary``（:ref:`配置：往上找最近的 .loommux/`）；不写是 None，取这个操作系统的原文（Linux 上是 ``systemd_scope``）。托管在 IPython 里的
守护者不读配置，由宿主交给 ``daemon`` 的 ``boundary``，意思相同。

名字从守护者一路交下去：``daemon`` 对象的 ``boundary`` 写着这一生用的是哪一种（看板与页面读它），``daemon.config`` 的日志也记着；拉起每一生时，
守护者按名字取守护者一侧的那一份，并把名字写进这一生的环境（``LOOMMUX_BOUNDARY``），kernel 里的守夜人扩展照它取 kernel 一侧的那一份。
用 kernel 的 Agent 的页面上不说这件事：换了边界，它下一步该做什么并不变。

``serve`` 在绑端口之前核对两样，不成立就不启动：

#. 设施的下限：``native.unmet()``。Linux 上真开一次自己的 pidfd，再经它对自己发一次信号 0：解释器没有 ``os.pidfd_open`` 时说出是哪个解释器、换一个新的构建
   （例如 ``uv python install 3.13`` 装最新的补丁版）；名字在、系统调用不通时（内核早于 5.3，或沙箱的 seccomp 拦了 ``pidfd_open`` 或 ``pidfd_send_signal``）
   说出是哪一个、系统的原话与要放行什么。都以 1 退出：环境起不来。只看名字在不在，后一种要到 kernel 开机、或进程树的守夜人收这一生时才撞上；
   守夜人经 pidfd 发 SIGKILL，拦下它的沙箱会让成员悄悄活下来。kernel 用守护者的解释器启动，这里查一次就是两边都查了。
#. 所选边界的前提：那一种的 ``unstarted_reason()``。``systemd_scope`` 用同样的参数开一次 scope，接住 systemd-run 的原话（精简的容器镜像里多半连 systemd-run 都没有，也说出来）；``process_tree`` 没有要开的
   东西。不成立时“配置不成立，守护进程不启动”，接着说用的是哪一种（写明的，或没写取的默认）、原话、这台机器上还能选哪几种，以 2 退出。

核对不是探测：探测是 loommux 自己去看环境，再替人挑一条路；核对不挑，只验部署的人选的（或默认的）那一种成不成立，把原来要到第一台 kernel
才撞上的失败提前到入口，并且说清楚。部署的人拿着原话就能自己去机器上复查，loommux 不另做一个体检命令。

默认取原文仍然无害：它不对时在入口当场拒绝，不会悄悄出错；在设计的那台 Linux 上它又恰好是对的，工作台上的人不必为一件不关他的事多写一行。

运行到一半 systemd 用户实例挂了，不是部署的人选错了，是环境在运行中出了故障：拉起这时失败，kernel 对象的 ``error`` 照旧是 systemd-run 的原话
（``unstarted_reason`` 在拉起没等到就绪时再问一次）。两条路各管一个时刻。

### 这一生的边界

守护者握着的不是 cgroup 的路径，是这一生的边界：``systemd_scope`` 是一个 scope（一个 cgroup），``process_tree`` 是进程组加上以 kernel 为根的
进程树，``job_object`` 是一个作业对象。核心里叫它 ``boundary``（:ref:`kernel 的一生：拉起、边界与收尾` 说的“拉起、边界与收尾”的那个边界），只用它的几样：道别时点一次名、请里面的停下、问还剩几个，收掉，读用量。
看板读的与回收收的仍是同一份（:ref:`看板：守护者去问，大家来看`）。

停下与重启时，先道别（:ref:`收掉以前先道别`），再收边界，最后请 jupyter_client 收它拉起的那一个进程。jupyter_client 先杀 kernel 的话，kernel 的后代
在这之间换了父进程，进程树就认不出它们；scope 上两种先后的结果一样：cgroup 不随父子关系变。

道别里 kernel 先走，进程树因此要在它走以前点名（``muster``）：把此刻以 kernel 为根的后代按进程身份记下来，之后请它们停下、问还剩几个、
收掉，都在“点到过的，加上此刻认得出的”里做。认过一次就一直认：父子关系断了，它也还是这一生的，它之后派生的也是。等 kernel 走的那几秒里它还在起新的
（接到中断时收拾现场、``atexit`` 里），所以等着的时候隔 0.1 秒再点一次，累加进去。scope 不靠父子关系，点名时什么都不做；留口的 ``job_object`` 也一样。

请停下（``ask``）是给里面每一个进程发 SIGTERM，要放过的（kernel 与守夜人）由守护者点名。拿进程号发，照 :ref:`号是身份：被指着时不再发`：scope 先开
pidfd，再核对它还在这个 cgroup 里，经 pidfd 发；进程树经 psutil，发之前核对进程身份。有一个发不动（以 root 跑着的），不碍着别的。“里面”连同它们自己
在底下开的子 cgroup：``cgroup.kill`` 收的是整棵，请停下、数个数也得是整棵。

道别时问平台的这几样都放在线程里做：进程树每问一次要扫一遍全机的进程，八台一起收时，在事件循环上做会占住它大半的时间（2026-12-23 两次量，五成七与九成二）。
扫的时候排队，一次一个线程：几个一起扫，每读一个文件都要抢一次 GIL，问一次从 3 毫秒慢到约半秒，点名就不够勤；排队以后事件循环只被占住一成。

kernel 进程自己退出时，守护者只读它的退出码，不收尸（``waitid`` 带 ``WNOWAIT``）：它的僵尸一直占着这个进程号，直到这一生由重启或回收结束、
jupyter_client 停进程时才收。进程树按进程组号与以 kernel 为根认成员；收早了，这个号可能被别的进程用上（例如同一个守护者拉起的另一台 kernel，
它也是自己进程组的组长），回收这一生时就会把别人的进程组当成成员收掉。scope 不靠进程号认，不受影响，这样做对它也无害。

### 号是身份：被指着时不再发

一个号要当身份用，只当它在还被指着的时候不会发给别人。loommux 自己发的号都守这一条：kernel 的号在一个守护者里按申请先后发，回收了也不再发
（:ref:`号与描述：号不变，描述可改`）；shellwork 的作业号在一生里只增不减。操作系统的进程号不守：进程被收尸，号就可以发给下一个进程，进程组号
在组里没人以后也一样。拿它去认、去发信号，隔了一会儿，指的可能已经是别人。同一个号前后两次看到的不是同一个东西，就是无锁编程里的 ABA 问题。

对付它向来是三招：

.. list-table::
   :header-rows: 1
   :widths: 14 30 56

   * - 招
     - 做法
     - 在 loommux 里
   * - 不复用
     - 号只增不减，或大得撞不上
     - kernel 的号在一个守护者里，shellwork 的作业号在一生里
   * - 带上代数
     - 号连同它这一代的标记一起认
     - 活得比守护者久的记录，kernel 的号连同守护者那一生（``ObjectLife``）一起记；进程号连同启动读数：守护者一侧的进程树用 ``psutil.Process`` 的身份，
       Linux 的守夜人读 ``/proc/<pid>/stat`` 的启动时刻
   * - 占住不放
     - 有人还指着，就不让它回收
     - kernel 自己退出时守护者只读退出码、不收尸，僵尸占着进程号与组号；pidfd 抓着那一个进程，号换了主人，经它发的信号只是落空；进程组还有
       成员时 Linux 不重发组号；``serve`` 先绑好端口再报地址

进程号与组号一招都不带，所以拿它们去认、去发信号的每一处，都自己补上一招：

* 守护者一侧的进程树：根和点过名的成员都留着进程对象，``is_running()`` 核对号是否仍指向同一代，psutil 逐个发信号前再核对一次。
  kernel 的僵尸仍占着组号，守护者照收组员；若根号已经换主，守护者不认新树和新组，也不向这个组号发信号。最后一次核对不能代替占住组号。
* Linux 的守夜人：拍下全部进程时连同启动时刻。kernel 的号已经在别的进程手里（启动时刻对不上），这一生的进程组就早已空了（组里还有人时组号不重发），
  什么都不认；成员逐个开 pidfd、再对一次启动时刻，经 pidfd 发。对进程组只在 kernel 还没退出时发：调用者是 kernel 自己或它的子进程，kernel 就还在，
  组号被它占着；对整组发还有逐个发没有的好处，派生到一半的进程也逃不掉。kernel 已经退出，组里剩下的按快照逐个收。
* scope 收掉这一生不靠号：cgroup 是一个有路径的容器，号复用碰不到它。请停下要靠号，先开 pidfd、再核对它还在这个 cgroup 里（:ref:`这一生的边界`）。
* macOS 的守夜人没有 pidfd，仍按 ``ps`` 列出的号发（:ref:`macOS 的译本`）。
* kernel 里的 shellwork 停作业时也对组号发信号。它是作业 leader 的父进程，先问 leader 收没收尸，收过尸再看号有没有被重发（shellwork 的 D-034）：
  没收尸是占住不放，收过尸以后组里还有人号就不重发，号被别的任务拿着就说明本组早空了。

Linux 的守夜人还剩两个窗口。一是核对“kernel 还是我的父进程”与对进程组发信号之间的几微秒。二是 kernel 退出、组里也空了，组号发给一个新组长，
新组长派生、再退出，几步都赶在守夜人列进程之前，它留下的组员就会被当成这一生的。进程号是循环着发的，同一个号要再发，先得绕完一整圈，两个窗口
都短得绕不完。

有两个号根本不是身份：0 与 1。``killpg(0, …)`` 是调用者自己的进程组，``killpg(1, …)`` 在 C 库里成了 ``kill(-1, …)``，发给调用者有权发信号的每一个进程
（2026-12-18 strace 实测；POSIX 写明小于等于 1 时 ``killpg`` 的行为未定义，IEEE Std 1003.1-2024，glibc 照传给 ``kill``）。那一天 shellwork 的一条测试拿 1 号进程的号构造进程树、拆掉核对看它红，
使用者名下的进程全部收到 SIGTERM。所以拿号发信号的出口都拒收小于等于 1 的号：守护者一侧的 ``ProcessTree``、两份守夜人的 ``reap``，
以及按号给一个进程发信号的 ``interrupt``、``kill``（Linux 那一份，macOS 直接引用；``os.kill`` 的 0 是自己整组，1 是 init，守护者以 root
跑在容器里时就是容器的 1 号进程）。正常路径上 kernel 的号不会是它们，拒收只为让一次失守的测试或以后的改动在这里报错，不至于收掉整个会话。

写一种新的边界、或在守夜人里多认一样东西，照这一条问一句：我用这个号的那一刻，它被谁占着？

### 守夜人与唤醒：职责留在 kernel 里，做法交给平台

``loommux.in_kernel.lifeline`` 与 ``loommux.in_kernel.wakeup`` 照旧是每个平台都加载的扩展，``--ext`` 清单不随平台变。扩展里留着
职责与 IPython 那一侧的事：取 ``JPY_PARENT_PID``、这一生的目录与这一生用的边界，请那一种边界起守夜人，起来了就关掉 ipykernel 的父进程轮询，
没起来就记下原因、让轮询照旧；唤醒在主线程上的第一格之前登记，留住平台交回的两端。守夜人怎样核对、怎样等、怎样收，是边界的一部分：
每种边界、在每个操作系统上一个独立的脚本，只用标准库。

### 译本跟上原文：类型检查按平台各跑一遍

门禁里 basedpyright 按每个操作系统各跑一遍。按 Linux 查的是门禁的类型检查车道：``pyproject.toml`` 写明 ``pythonPlatform = "Linux"``（不写就按
``All`` 查，什么平台的接口都当作存在，查不出误用），排除 Linux 上没有的那几份（``macos/``、``windows/``、``job_object/``、``process_tree/macos/``）。
别的操作系统由 ``tests/repository/test_platforms.py`` 各跑一遍：拿 pyproject 的设置换上那个平台，点名核心、那个操作系统上有的设施与边界，以及它
自己的测试（``tests/platforms/macos``），写成一份临时配置再跑。不在项目里直接点名：落在 ``exclude`` 里的文件点名了也不查，那个平台的那一份正被
它排除，查不到也是 0 错；所以这条测试还数一数查了几份。每一遍里，选择处的 ``here: 接口 = native`` 与带类型的两张表就是一致性检查：原文的接口
加了一项、哪一份没跟上，Linux 上的门禁当场不过（loommux#029 实测）。核心代码误用了只有某个平台才有的接口（``os.pidfd_open``、``signal.SIGUSR1``），
别的平台那几遍也会报出来。


## 进程树在 Linux 上

没有 systemd 用户实例的 Linux（多数容器与云沙箱）选 ``process_tree``。守护者一侧与 macOS 共用 ``process_tree/keeper.py``；设施仍是 Linux
的原文（pidfd、``/proc``）；kernel 一侧与守夜人是 ``process_tree/linux/`` 自己的一份。

* 边界：argv 原样，jupyter_client 拉起时已经开新会话，kernel 从第一条指令起就是它自己进程组的组长。就绪以后核对 kernel 是组长、不是守护者
  的进程组。一次扫描里，守护者从进程号新取对象，不复用枚举器跨轮缓存的对象。它按组号认同组成员，按父子关系找出根、组员与点过名的成员的后代，
  沿父子关系往下找以前先核对父进程没有换主。收掉时逐个发 SIGKILL，再对仍由根占着的进程组发一次。
* 身份：Linux 上 ``create_time()`` 把开机以来的启动滴答换成墙上时刻，电脑睡醒后校时，同一个进程的这个数就可能变化（loommux#070）。
  psutil 7.2.2 在 Linux 与 macOS 上用不随校时改变的启动读数连同 PID 实现进程对象的相等与哈希。守护者依靠这个身份跨轮认成员，
  也用它作 CPU 账本的键；否则一次校时就把活着的同一个进程算成已经退出的一份和刚来的另一份。
* 用量：成员的常驻内存（rss）与 CPU 合计，记住退出的成员最后一次读到的 CPU，累计才单调。rss 把每个成员都在用的共享库各算一遍，比 scope 的工作集偏多，
  与 macOS 一样；不读 ``smaps``：看板每两秒读一轮，逐个读它太贵。
* 开不起来时没有另一个工具的话：拉起不经过别的工具，``unstarted_reason`` 是 None。
* 守夜人：kernel 开机时先核对自己是自己进程组的组长，不是就不起，轮询照旧：守夜人收的时候对这个组发 SIGKILL，认错了组，收掉的可能是终端。
  再照原文开守护者的 pidfd、核对父进程仍是守护者，不成立就当场收。守夜人在自己的会话里，拿着交来的 pidfd，自己再开 kernel 的 pidfd、读下 kernel 的
  启动时刻，再核对自己的父进程仍是 kernel（与原文先开 pidfd、再核对同一个道理：核对成立，读到的就是活着的 kernel 的），然后等两个里先变得可读的那一个。守护者先退出，它删掉这一生的
  目录，按 ``/proc`` 拍下 kernel 的进程组与以 kernel 为根的进程树，逐个经核对过的 pidfd 发 SIGKILL，kernel 还没退出时再对进程组发一次
  （:ref:`号是身份：被指着时不再发`）。kernel 先退出，它跟着退出，剩下的归守护者收：它是 kernel 的子进程、又在自己的会话里，kernel 一死就过继走了，
  守护者的边界认不出它，留着只会等到守护者退出，再去收一个早已不在的进程组。列进程读 ``/proc/<pid>/stat``，不调 ``ps``：精简的容器镜像里没有它。

不承诺的，与 macOS 相同：用新会话逃出进程组、又在收之前过继走的进程认不出。双重 fork（派生、``setsid``、父进程马上退出）的孤儿当场就过继给了
最近的 subreaper，kernel 活着时也不在树里；kernel 自己先死时，它用新会话起的后代也一样；道别时在最后一次点名以后、kernel 走以前的那不到 0.1 秒里用新会话起的也一样。想收紧一档的做法记在 loommux#049。

``systemd_scope`` 开得起来的机器上也可以选 ``process_tree``，只是弱一档；看板的内存也换成上面那个偏多的口径。

在 Linux 上跑的，都在门禁里：``tests/platforms/test_process_tree.py`` 测边界与守夜人（收得掉新会话逃出的后代、CPU 单调、守夜人的两种先后、
开机时守护者已经不在、不是组长不起；kernel 已经退出时，组号已在别人手里的不碰、组里剩下的照样收；号换了主人的成员不收）；``tests/platforms/test_process_tree_life.py`` 以 ``process_tree`` 托管一生，其中一条在没有 systemd 用户实例的
环境里（``XDG_RUNTIME_DIR`` 指到空目录，``tests/support/machines.py``）起真的 ``serve``、``kill -9`` 它，看守夜人收尾；``tests/cli/test_serving.py``
在同样的环境里看 ``serve`` 拒绝开不起来的 scope，也拒绝没有 ``os.pidfd_open`` 的解释器、调不通它的机器，与调不通 ``signal.pidfd_send_signal`` 的机器。

工作台以外的 Linux，由 CI 的 ``linux`` 看着：GitHub 托管的 Ubuntu 26.04 上，把要发出去的那一份装进全新的环境，systemd 的 scope 与进程树各验收一遍
（贡献指南的 :ref:`验收：装好的那一份真的用得了`）。2026-12-22 实测，Ubuntu 26.04 与 24.04 的托管机器都有 systemd 用户实例（``XDG_RUNTIME_DIR`` 已经设好，
``systemd-run --user --scope`` 开得了），两种边界都走得通；非特权的用户命名空间开不了，所以 ``own_world`` 的测试不在那里跑（:ref:`会收进程的代码怎样测`）。


## macOS 的译本

与 Linux 一样、直接引用原文的设施：中断与杀（只发给这一个进程）、只看不收、ZMQ 的 ipc、``pass_fds``、等日志管道写得进、``SIGUSR1``、fork 之前的钩子、
唤醒（事件循环同样是选择器，同样没有登记唤醒描述符）。边界只有 ``process_tree`` 一种，守护者一侧与 Linux 共用（见 :ref:`进程树在 Linux 上`）。
不一样的：

* 等退出：kqueue 登记 ``KQ_FILTER_PROC`` 与 ``KQ_NOTE_EXIT``，kqueue 的描述符本身可以等，只看不收。
* 工作目录：psutil。
* 连进来的是谁：原文一次读完全机的 TCP 连接，macOS 上那要 root，所以逐个进程问它自己的连接。
* 拉起时的环境：``sysctl`` 的 ``KERN_PROCARGS2``，以标准库的 ctypes 读，与 ``/proc/self/environ`` 是同一样东西。venv 的 ``bin/python`` 在
  macOS 上是启动器，带着 ``__PYVENV_LAUNCHER__`` 与 ``__CF_USER_TEXT_ENCODING`` exec 真解释器，读到的环境里有这两项（CI 实测）；kernel 只取
  颜色那四项，不受影响。
* 用量的内存取 rss：它走 ``proc_pidinfo``，同用户的进程在开着 SIP 的 Mac 上也读得到。CI 上一个占 64 MB 的子进程 rss 81.9 MB、uss 72.5 MB，
  一个进程约多 9 MB。不取 uss 的理由在“考虑过、因何不取”。
* 守夜人（``process_tree/macos/``）：kernel 开机时先核对自己是自己进程组的组长，不是就不起；再核对父进程仍是守护者，不是就当场收。kqueue 不随
  fork 传下去，登记与登记以后的核对都由守夜人自己做：登记守护者与 kernel 两个的退出，再核对自己的父进程仍是 kernel、kernel 的父进程仍是守护者。
  守护者先退出，它删掉这一生的目录，收掉 kernel 的进程树与进程组（脚本里用 ``ps`` 列出进程）。kernel 先退出，它跟着退出，剩下的归守护者收。
  孤儿过继给 1 号进程 launchd，没有 subreaper。

不承诺的同 :ref:`进程树在 Linux 上`，再多一条：没有 pidfd，守夜人按 ``ps`` 列出的进程号逐个发，kernel 已经退出时也按组号发一次，号在列出与发之间
换了主人就会打到别人（:ref:`号是身份：被指着时不再发`）。守护者临时目录下的套接字路径要短于 104 字节（估算约 87）。

在 macOS 上跑的：CI 用 GitHub 托管的 macOS 26 arm64 机器（``.github/workflows/ci.yml``，每次推到 main 与每个拉取请求），从仓库建页面
与分发物（先 sdist、再从 sdist 建 wheel），装进全新的环境，跑译本自己的测试：守护者一侧（kqueue 等退出、进程组加进程树的边界、CPU 单调、
工作目录）、kernel 一侧与守夜人（拉起时的环境、守护者与 kernel 两种先后、开机时守护者已经不在、不是组长不起），以及装好的 loommux 托管
一生（``test_life.py``：交格子、工作目录、看板读数、中断只打前台、重启、回收、守护者停下与被杀）。2026-12-10 第一次全绿：18 条，CPython
3.13.17（run 48554801690）。Linux 上按 Darwin 跑的类型检查守着它与原文的接口一致、它与它的测试只用 macOS 有的接口。它自己的测试在
``tests/platforms/macos``，带自己的 ``pytest.ini``，只在 macOS 上点名跑；门禁不收它们（:ref:`门禁`）。


## Windows：留好的口

选择处有它：设施在 ``platforms/windows/``，边界在 ``platforms/job_object/``，接口的每一项都在，签名对得上，说明写 Windows 上要怎样，函数体说
还没有译本。拉起 kernel 时 ``enclose`` 说“loommux 还没有 Windows 的译本（loommux#029）”，kernel 对象记为没能启动、原因就是这一句，不在半路以
``AttributeError`` 之类失败。拉起路径上走在它前面的两样不能先说，照实测写成了 Windows 上的做法：``transport``（TCP）在 ``KernelProcess`` 的构造里，
在监督的舱壁之外，抛出会带倒整个监督；``hand_over``（交可继承的句柄）在日志管道开好以后、收管道的 ``try`` 之前，抛出会漏掉管道的两端。守护者开机
时调的 ``dump_stacks_on_request`` 与 ``serve`` 入口核对的 ``unmet`` 什么都不做：守护者这一侧不因译本缺着起不来（它此刻起来就停，是下面上游的那一件）。
kernel 一侧一项都走不到，全说还没有译本。以后照下面这些实测写（数字与复现在 loommux#029）：

* 通信走 TCP，开 jupyter_client 的 CurveZMQ 传输加密。
* 边界是作业对象（``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``）。要在真解释器起来之前装上：venv 的启动器会再派生真解释器。实测挂起拉起
  （``creationflags=CREATE_SUSPENDED`` 经 jupyter_client 原样交给 ``Popen``）、装进作业、再恢复可行；另一条路是照 systemd-run 的样子写一个
  先进作业、再派生 kernel 的小壳，与原文的“拉起”同形。守护者持有作业的唯一句柄，守护者消失时系统收掉整组：守夜人用不着。
* 中断走 jupyter_client 的中断事件，只落到 kernel 进程，与“中断只打前台”同义；事件句柄由 Windows 那一份在拉起时按进程号记下。
  ``ParentPollerWindows`` 同时管中断与父进程，不能关。工作目录要读真解释器的，不是启动器的。
* 拉起时的环境是 ``nt.environ``；没有 fork，fork 之前的钩子什么都不做；事件循环是 Proactor，已经登记了唤醒，唤醒什么都不做。
* ``close_fds=False``：可继承的句柄会漏给每个 kernel 的子孙。日志管道换成可继承的句柄交过去，拉起时互斥。
* 上游的两件：Hypermorph 的 ``RuntimeServer.serve_signals`` 在 Windows 上用 ``anyio.open_signal_receiver``，抛 ``NotImplementedError`` 以后
  服务器立即停下，``loommux serve`` 起来就停；ipykernel 的 ``ParentPollerWindows`` 用 ``_thread.interrupt_main()``，阻塞的 C 调用要等它返回，
  换成 ``signal.raise_signal`` 实测 1.0 秒就叫醒了 ``time.sleep``。


## 边界

* 整套测试只在工作台的 Linux 上跑：它离不开只在工作台里的 testguards。CI 上，macOS 跑的是译本自己的测试与装 wheel 的冒烟，Linux 跑的是装好那一份的验收。
* ``process_tree`` 守得住的弱一档：进程组加进程树，不是 cgroup（见 :ref:`进程树在 Linux 上`）。
* pidfd 要调得通：uv 装的 CPython 3.13.6 没有 ``os.pidfd_open``，3.13.18 有；内核要 5.3 以上，沙箱要放行 ``pidfd_open`` 与 ``pidfd_send_signal``。
  调不通时 ``serve`` 不启动。
* Docker 与 Kubernetes 默认的容器、系统容器与 PID 命名空间还没有人走过（loommux#049）。
* Windows 起不了 kernel。


## 考虑过、因何不取

**按能力探测。**“没有 ``/proc/self/cgroup`` 就不起守夜人”“唤醒描述符已经有人登记就跳过”“没有 fork 就不挂钩子”：这些判断在原文的环境里
永远不成立，却写在原文里，读的人要去想什么时候会没有。差异成束地变，拆成能力就抄成了 N 份；在差异一起变的粒度上选，两个方向各选一次就够。

**原文里写退路：systemd-run 开不了 scope 就退到进程组。**2026-12-10 否掉的是这一条，今天照旧否：原文里多出一条在它的环境里不会走的路，而且退是
悄悄的，部署的人以为自己有 cgroup 的保证。豆包的补丁正是这样改了 ``linux/keeper.py`` 的五个函数，还丢了守夜人（kernel 一侧见了不是 scope 就不起）。
进程树现在是与 scope 平级的一种边界，由部署的人在配置里选，原文不知道它。

**serve 启动时探测 systemd 用户实例，不在就自动用进程树。**替部署的人做了一个看不见的决定：工作台上用户实例哪天挂了，故障就变成“能跑但更弱”，
谁也不知道。环境是什么，部署的人最清楚；拒绝时把原话与别的选择交给他。

**不给默认，每次都要部署的人写明边界。**要人必言之，防的是悄悄害人的默认（《设位录》卷四）；这里的默认失败在入口当场拒绝、说清原话，
不悄悄，在设计的那台 Linux 上它又恰好对。

**在原文里给没有 ``os.pidfd_open`` 的解释器写替身：一条 ``waitid`` 线程加一根自管道（豆包的补丁）。**内核支持，只是旧的解释器构建没带上，
升级就消失；替身是原文里又一条“没有……时”，还要连带改 kernel 一侧开 pidfd 的那一处。定成下限，在入口说出换哪个。

**边界留在设施那一份里：Linux 的 ``keeper.py`` 同时就是 scope，只加一张按名字的表。**两个方向叠在一个文件里，读的人看不出哪几样会在同一个
操作系统里换；进程树要从 macOS 的文件里借，Linux 的边界去引 macOS 的代码。

**进程树的守夜人在 Linux 上也调 ``ps`` 列进程。**与 macOS 那一份一样的写法，可精简的容器镜像里没有 procps，而容器正是这种边界要去的地方。

**把 kernel 设成 subreaper，让进程树一直是全的。**实测属性跨 ``execve`` 保留，双重 fork 的孤儿会过继给 kernel；可过继来的孤儿退出以后成了 kernel
名下的僵尸，ipykernel 不收（推断），有没有人被这个洞绊到也还没验过。这次不做，记在 loommux#049。

**守夜人留在 kernel 的进程组里，占着组号。**组里有它，组号就一直不会再发，对进程组发信号永远打不到别人。可守夜人开在自己的会话里，为的正是中断与
对进程组发的信号打不到它（:ref:`守护者不在了，这一生自己收掉`）：一次对整组的 SIGINT 收掉了守夜人，这一生就没人守了。

**对进程组发信号经 kernel 的 pidfd（Linux 6.9 的 ``PIDFD_SIGNAL_PROCESS_GROUP``）。**它按 pidfd 指着的那个进程组发：组长被收尸以后，组里剩下的
照样收得掉（2026-12-18 在 WSL 的 6.18 上实测），组号换了主人也打不到别人，一招补全。可进程树这种边界要去的是容器与云沙箱，宿主的内核常常早于 6.9
（Ubuntu 22.04 是 5.15）；定成下限，就把它要服务的机器挡在门外。快照连同启动时刻在 5.3 以上都做得到，只剩一个要绕完一整圈进程号的窗口。

**译本继承 Linux 的 ``KernelProcess``，覆写它的私有方法。**脆弱的基类：Linux 改内部结构时译本悄悄坏，而 Linux 上又跑不到它。

**拿 jupyter_client 的 provisioner 当骨架。**中断由对象拿进程号直接发，看板的读数与工作目录不是它的概念，它在 POSIX 上发信号偏好 ``killpg``
本来就要改写，按名字经 entry point 找又多一层看不见的间接。Windows 那一份在里面用它的中断事件，是借它的一件工具。

**问平台写在核心里，或写在 ``platforms/__init__.py``。**前者让平台的名字进了原文；后者违背包根只是目录，而且 kernel 导入它就会牵出守护者那一侧的
依赖。

**导入钩子、猴子补丁。**换掉的是什么、在哪里换的，读代码的人看不见。

**每个平台一个单独的发行包，按环境标记安装。**核心仍要问“装没装译本”，Linux 上答案永远是没装，等于把“没有”写回原文。

**ABC 声明接口，或一条运行时的签名对齐测试。**ABC 漏了方法要到实例化时才报；运行时的测试要在 Linux 上导入另外两个平台的模块，逼着译本把
每一处平台专属的访问推迟进函数体里。按平台各跑一遍的静态检查两样都不要（实测见 loommux#029）。

**把守夜人与唤醒整块挪进平台的目录。**职责离开了 kernel 里（:ref:`各归其位`），``--ext`` 清单随平台变，平台还要认识 ipykernel。

**中断挪进 ``KernelProcess``。**kernel 对象就得握住监督手里的进程，或者经监督走一趟事务，拆掉的正是“信号在对象里直接发”要保的那一层。

**macOS 上由守护者把拉起时的环境塞进一个环境变量交给 kernel。**守护者那一侧要为它开一个口，Linux 上这个口什么都不做，等于为别的平台在
原文里开了口；``KERN_PROCARGS2`` 是 ``/proc/self/environ`` 的等价物，没有真机的风险由 CI 上 macOS 的测试兜。

**macOS 不起守夜人，只靠 ipykernel 的父进程轮询。**kernel 会退出，它用新会话起的任务（例如 shellwork 的作业）一直挂着；kqueue 能等任意
同用户进程退出，守夜人在 macOS 的边界上做得到。

**macOS 的看板内存取 uss。**uss 是成员独占、收掉就还回来的那部分，比 rss 贴近原文的工作集，可它要 ``task_for_pid`` 拿到成员的 task：
开着 SIP 时苹果平台程序（``/bin/sleep`` 之类）谁都拿不到，同用户的进程还要看开发者模式，读不到时看板悄悄少算。CI 那台读得到 uss，是因为
它关着 SIP、开着开发者模式（``csrutil status``、``DevToolsSecurity -status`` 实测），推不到普通的 Mac 上。第二个理由：成员 exec 或退出途中，
psutil 7.2.2 逐段走内存区域的 ``mach_vm_region`` 失败，抛 ``RuntimeError``，不换成 ``NoSuchProcess``（``psutil/arch/osx/proc.c``）；CI 上
试改的那一次撞上了，它从 ``usage()`` 冒出去，看板的来源随之坏掉（loommux#031）。

**模块按功能起名（life、guard）。**``guard`` 撞上 Hypermorph 的 ``@guard``，``life`` 撞上 Hypermorph 的 ``ObjectLife`` 与看板读数的 ``Life``；
照用它的那一处起名，与按进程分包一致。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 原文与译本
     - OpenSSH Portable：OpenSSH 只为 OpenBSD 写，可移植版另有 ``openbsd-compat/``
     - 原文只为一个系统写，别处由一层补上，核心不为它们改
   * - 一处问平台，各份各自纯粹
     - CPython 的 ``os.path`` 在 ``os.py`` 里选 ``posixpath`` 或 ``ntpath``；``asyncio`` 选 ``unix_events`` 或 ``windows_events``；psutil 选
       ``_pslinux``、``_psosx``、``_pswindows``
     - 选一次，之后的代码只用选出的那一份
   * - 把“是哪个操作系统”“用哪种边界”各藏进一处
     - David Parnas，“On the Criteria To Be Used in Decomposing Systems into Modules”（1972）
     - 一个模块藏住一个可能会变的设计决定；两个各自会变的决定，两处
   * - 号是身份的三招
     - 无锁编程的 ABA 问题与给指针加的版本号；Linux 5.3 为进程号回收的竞态加的 pidfd；psutil 以进程号连同创建时刻认进程
     - 号复用是同一类问题，对付它的是不复用、带上代数、占住不放
   * - 同一个 Linux 上管进程的方式由部署的人在配置里说
     - kubelet 的 ``cgroupDriver``（``systemd`` 或 ``cgroupfs``）；podman 的 ``containers.conf`` 里的 ``cgroup_manager``
     - 控制模型是部署的一项事实，写在配置里，程序照它做
