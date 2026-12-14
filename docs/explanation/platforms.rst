# 平台：Linux 是原文，别的平台是译本

loommux 照 Linux 的形状设计：一生一个 cgroup，用 pidfd 等进程退出，守夜人在守护者消失时收掉这一生。这一篇说碰操作系统的代码住在哪里、
别的平台怎样照着它译过去、类型检查怎样守住译本跟上原文，以及 macOS 的译本做到哪里、Windows 留了什么口。别的篇写的都是 Linux。


## 服务于谁

* 改 Linux 代码的人：读的是只有 Linux 的原文，不必去想“这一句在别的平台上会怎样”；改了向操作系统要的那几样，知道哪几份译本要跟着改。
* 写译本的人：照原文的接口一样样译，知道每一样在这个平台上有没有等价的，没有的写明不承诺。
* 在 macOS 上用 loommux 的人：知道它在那里守得住什么、守不住什么。


## 约束

下面每一条都出自实测、源码或小亮定下的意志，推出的形状由它们推出。实测的数字与复现在 loommux#029。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - 小亮定下的（2026-12-10）：loommux 主要服务 Linux，一切按 Linux 的形状设计；平台之间的差异集中在一个子包里；Linux 的代码里不出现在
       Linux 上永远不成立的“没有……时”；macOS 做完整，Windows 留好位置
     - Linux 的代码是原文，别的平台是译本；原文不为译本改形状，也不知道有哪些译本
   * - 摩擦只来自一个事实：这是哪个平台。拆成能力探测（“没有 ``/proc/self/cgroup`` 就……”“没有 fork 就……”），一份知识就抄成了 N 份，
       还会造出“有 ``/proc`` 却没有 pidfd”这类不会出现的组合
     - 按平台分，只在一处问平台
   * - 代码按“在哪个进程里跑”分包；kernel 有开机预算，kernel 里的代码不带守护者的依赖（psutil 等）（:doc:`architecture`）
     - 平台的代码同样按进程切开；守护者与 kernel 各问一次平台，kernel 那一次只牵出标准库
   * - 包根与子包的 ``__init__`` 只是目录，不导入别的模块（:doc:`architecture`）
     - 问平台的那两处是两个模块，不在 ``__init__`` 里
   * - 每样东西住在哪里由它的职责定（:ref:`各归其位`）：守护者不在时的收尾住在这一生的守夜人，各 kernel 的读数住在看板。职责不随平台变，
       变的是做法
     - 扩展、监督、看板都留在原处；平台只交出操作系统那几行
   * - 中断由 kernel 对象拿着进程号直接发，不经过监督：它只写下最后操作，信号是发出去就收不回的外部副作用（``keeper/kernel.py`` 的
       ``interrupt``，:ref:`中断只打前台`）
     - 向操作系统要的操作按进程号说话，这是 Linux 的说法；别的平台需要别的东西，由那份译本自己记下
   * - 守夜人以 ``python -I -S`` 运行，site-packages 不在路径上（:ref:`守护者不在了，这一生自己收掉`）
     - 守夜人的脚本每个平台一个独立文件，只用标准库，不导入 loommux；Windows 上只能用 ctypes，用不了 pywin32
   * - basedpyright 1.40.2（实测）：模块可以当 Protocol 的实现；``if``/``elif`` 的 ``sys.platform`` 被当成静态条件，``match`` 不被；
       命令行 ``--pythonplatform Darwin``、``Windows`` 能按那个平台查，漏了接口里的一项当场报出；``executionEnvironments`` 按目录换
       ``pythonPlatform`` 对 typeshed 里按平台写的条件不起作用；不写 ``pythonPlatform`` 时按 ``All`` 查，各平台的接口都当作存在；ABC 漏了
       方法要到实例化时才报；命令行点名的文件落在配置的 ``exclude`` 里也不查（“No source files found”，0 错）
     - 每个平台的那一份声明成接口的实现，门禁按三个平台各跑一遍类型检查：没有 Mac，Linux 上也知道译本跟没跟上。别的平台那一遍另写一份
       配置，数一数查了几份
   * - jupyter_client 8.10（读码）：POSIX 上拉起 kernel 时开新会话，进程组号就是 kernel 的进程号，停 kernel 对进程组 SIGKILL；
       Windows 上 ``JPY_PARENT_PID`` 是父进程的句柄，中断走 ``JPY_INTERRUPT_EVENT`` 事件句柄，``close_fds=False``；kernel provisioner 管拉起、
       发信号、杀、等与清理，可它在 POSIX 上发信号偏好 ``killpg``
     - macOS 的边界（进程组）由 jupyter_client 现成地开好；Windows 的中断与父进程句柄照它的机制
   * - macOS（推断，没有真机）：kqueue 的 ``KQ_FILTER_PROC``、``KQ_NOTE_EXIT`` 能等任意同用户进程退出（psutil 的 ``wait_pid_kqueue`` 就这样等）；
       没有 ``/proc``；``os.environ`` 与 ``posix.environ`` 是同一个字典，ipykernel 改写一个就改写了另一个（Linux 上实测）；``sysctl`` 的
       ``KERN_PROCARGS2`` 读得到进程 exec 时的原始环境；孤儿过继给 1 号进程 launchd，没有 subreaper；Unix 套接字的路径上限是 104 字节
     - macOS 的每一样都有能用的等价物，边界弱一档（进程组加进程树，不是 cgroup）
   * - Windows 11（实测）：没有 ZMQ ipc；中断事件只落到 kernel 进程，Python 代码与异步格子一秒内停下，阻塞的 C 调用等它返回才停；venv 的
       ``Scripts\python.exe`` 是启动器，真解释器是它的子进程；挂起拉起、装进作业对象、再恢复，作业里有全部后代，关作业句柄一个不剩；
       kernel 的事件循环是 Proactor，已有唤醒套接字；没有 fork、pidfd、``SIGKILL``、``SIGUSR1``
     - 每一样都有等价的或本来就用不着，可做法与 Linux 差得远：这一次只留口，事实先记下


## 推出的形状

### 一个子包，一个进程问一次平台

.. code-block:: text

   loommux/platforms/
       keeper.py       守护者进程向操作系统要的几样：接口，与选出本机的那一份
       in_kernel.py    kernel 进程向操作系统要的几样：接口，与选出本机的那一份
       linux/          原文：keeper.py、in_kernel.py，与守夜人的脚本 warden.py
       macos/          译本：同样三份；与 Linux 一样的几样直接引用原文
       windows/        留口：keeper.py、in_kernel.py

全项目只有 ``platforms/keeper.py`` 与 ``platforms/in_kernel.py`` 问 ``sys.platform``，各写一串 ``if``/``elif``，选出本机的那一份，
末尾一行 ``here: 接口 = native`` 声明它是接口的实现。两处而不是一处，因为它们在两个进程里：kernel 那一份只用标准库，守护者那一份
可以用 psutil（:doc:`architecture` 的开机预算）。名字照用它的那一处起（``keeper``、``in_kernel``），与代码按进程分包是同一个说法。

守护者与 kernel 里的代码只经这两个模块碰操作系统：``native.interrupt(pid)``、``native.launched_environment()``……它们读起来仍是 Linux 的
形状，不知道有哪些译本。

### 接口照 Linux 写，平台只认操作系统

接口是两个 Protocol，每一项的说明写 Linux 上的意思；译本照这个意思译。每一项都是今天 Linux 代码里碰操作系统的那几行，搬出来以后
原处只剩调用：

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - 守护者一侧
     - Linux 的原文
     - 用在
   * - 让 kernel 从第一条指令起就在这一生的边界里
     - argv 前加 ``systemd-run --user --scope``，它进了 scope 再 exec 成 kernel
     - 拉起
   * - 就绪以后认出这一生的边界；拉起到一半就收时，问边界立起来没有、进程还在不在
     - 读 ``/proc/<pid>/cgroup``，必须是一个 scope 且不是守护者的；``waitid`` 带 ``WNOWAIT`` 只看不收
     - 拉起、停下
   * - 边界：收掉这一生，读它此刻的用量
     - 写 ``cgroup.kill``；读 ``memory.current``、``memory.stat``、``cpu.stat``
     - 停下与重启、看板
   * - 一个在进程退出时变得可读的描述符
     - pidfd
     - 监督发现 kernel 自己退出
   * - 中断与杀一个进程
     - ``SIGINT``、``SIGKILL``，只发给这一个进程
     - kernel 对象的中断、监督出错时
   * - 进程此刻的工作目录
     - 读 ``/proc/<pid>/cwd``
     - 一格结束时
   * - kernel 的通信方式；把日志管道交给 kernel
     - ZMQ 的 ipc；``pass_fds``
     - 拉起
   * - 拉起失败时那个边界工具自己的话
     - 用同样的参数再开一次 scope，接住 systemd-run 的原话
     - kernel 对象的 ``error``
   * - 卡住时打出所有线程的栈
     - ``SIGUSR1`` 交给 faulthandler
     - 守护进程的入口

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - kernel 一侧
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
   * - 守护者消失时收掉这一生的守夜人
     - 核对这一生是自己的 scope，pidfd 打开守护者、核对父进程仍是它，拉起 ``warden.py``
     - 守夜人

平台的代码只认操作系统：不导入 anyio、Jupyter 的库、Hypermorph，也不写日志。要等的（隔一会儿问一次边界、等描述符变得可读）由调用方
在事件循环上等；要记的由调用方记，平台交回的结果足够它记：守夜人没起来时交回原因，调用方照旧记 ``lifeline.absent``；拉起到一半等不到
边界时交回 None，调用方照旧记 ``kernel.boundary_missing``。``platforms`` 因此与 ``contract`` 同在最底下、互不相识。

### 这一生的边界

守护者握着的不再是 cgroup 的路径，是这一生的边界：Linux 上是 systemd 的 scope（一个 cgroup），macOS 上是进程组加上以 kernel 为根的
进程树，Windows 上是作业对象。核心里叫它 ``boundary``（:doc:`life` 说的“拉起、边界与收尾”的那个边界），只用它的两样：收掉、读用量。
看板读的与回收收的仍是同一份（:ref:`看板：守护者去问，大家来看`）。

停下与重启时，先收边界，再请 jupyter_client 收它拉起的那一个进程。jupyter_client 先杀 kernel 的话，kernel 的后代在这之间换了父进程，
没有 cgroup 的平台就认不出它们；Linux 上两种先后的结果一样：cgroup 不随父子关系变。

### 守夜人与唤醒：职责留在 kernel 里，做法交给平台

``loommux.in_kernel.lifeline`` 与 ``loommux.in_kernel.wakeup`` 照旧是每个平台都加载的扩展，``--ext`` 清单不随平台变。扩展里留着
职责与 IPython 那一侧的事：取 ``JPY_PARENT_PID`` 与这一生的目录，请平台起守夜人，起来了就关掉 ipykernel 的父进程轮询，没起来就记下
原因、让轮询照旧；唤醒在主线程上的第一格之前登记，留住平台交回的两端。守夜人的脚本是平台的一部分，每个平台一个独立文件，只用标准库。

### 译本跟上原文：类型检查按平台各跑一遍

门禁里 basedpyright 按每个平台各跑一遍。按 Linux 查的是门禁的类型检查车道：``pyproject.toml`` 写明 ``pythonPlatform = "Linux"``（不写就按
``All`` 查，什么平台的接口都当作存在，查不出误用），排除另外两个平台的那一份。别的平台由 ``tests/repository/test_platforms.py`` 各跑一遍：拿 pyproject
的设置换上那个平台，点名核心、那个平台的那一份与它自己的测试（``tests/platforms/macos``），写成一份临时配置再跑。不在项目里直接点名：落在
``exclude`` 里的文件点名了也不查，那个平台的那一份正被它排除，查不到也是 0 错；所以这条测试还数一数查了几份。每一遍里，选择处的
``here: 接口 = native`` 就是一致性检查：原文的接口加了一项、哪一份没跟上，Linux 上的
门禁当场不过（loommux#029 实测）。核心代码误用了只有某个平台才有的接口（``os.pidfd_open``、``signal.SIGUSR1``），别的平台那几遍也会报出来。


## macOS 的译本

与 Linux 一样、直接引用原文的：中断与杀（只发给这一个进程）、ZMQ 的 ipc、``pass_fds``、等日志管道写得进、``SIGUSR1``、fork 之前的钩子、
唤醒（事件循环同样是选择器，同样没有登记唤醒描述符）。不一样的：

* 边界：jupyter_client 拉起时已经开新会话，进程组就是这一生的边界，再加上此刻以 kernel 为根的进程树（psutil）：用新会话起任务的工具
  （例如 shellwork 的作业）逃出了进程组，仍在 kernel 名下。就绪以后核对 kernel 是它自己进程组的组长、不是守护者的进程组。只认不早于 kernel
  拉起的进程：kernel 不在以后，它的进程号可能被别的进程用上。收掉是对这两样的并集逐个发 SIGKILL，再对进程组发一次。读用量是它们的内存与
  CPU 合计。内存取 rss：它走 ``proc_pidinfo``，同用户的进程在开着 SIP 的 Mac 上也读得到。代价是每个成员都在用的共享库各算一遍，比原文的
  工作集（与 PSS 只差十几 MiB）偏多：CI 上一个占 64 MB 的子进程 rss 81.9 MB、uss 72.5 MB，一个进程约多 9 MB。不取 uss 的理由在
  “考虑过、因何不取”。CPU 记住退出的成员最后一次读到的用量，累计才与 cgroup 的 ``usage_usec`` 一样单调，看板两轮之差不会是负数。拉起不经过
  别的工具：argv 原样，就绪以后边界立刻认得出，拉起失败时没有另一个工具的原话。
* 等退出：kqueue 登记 ``KQ_FILTER_PROC`` 与 ``KQ_NOTE_EXIT``，kqueue 的描述符本身可以等，只看不收。
* 工作目录：psutil。
* 连进来的是谁：原文一次读完全机的 TCP 连接，macOS 上那要 root，所以逐个进程问它自己的连接。
* 拉起时的环境：``sysctl`` 的 ``KERN_PROCARGS2``，以标准库的 ctypes 读，与 ``/proc/self/environ`` 是同一样东西。venv 的 ``bin/python`` 在
  macOS 上是启动器，带着 ``__PYVENV_LAUNCHER__`` 与 ``__CF_USER_TEXT_ENCODING`` exec 真解释器，读到的环境里有这两项（CI 实测）；kernel 只取
  颜色那四项，不受影响。
* 守夜人：kernel 开机时先核对自己是自己进程组的组长，不是就不起，轮询照旧：守夜人收的时候对这个组发 SIGKILL，认错了组，收掉的可能是
  终端。再核对父进程仍是守护者，不是就当场收。kqueue 不随 fork 传下去，登记与登记以后的核对都由守夜人自己做：登记守护者与 kernel 两个的
  退出，再核对自己的父进程仍是 kernel、kernel 的父进程仍是守护者（与 Linux 先开 pidfd 再核对同一个道理）。守护者先退出，它删掉这一生的
  目录，收掉 kernel 的进程树与进程组（脚本里用 ``ps`` 列出进程）。kernel 先退出，它跟着退出，剩下的归守护者收：它是 kernel 的子进程、又在
  自己的会话里，kernel 一死就过继给了 launchd，守护者的边界认不出它，留着只会等到守护者退出，再按一个可能已被复用的进程号去收。守夜人起来
  以后同样关掉 ipykernel 的父进程轮询：守夜人收的时候 kernel 还活着，它的后代还认得出。

不承诺的：用新会话逃出进程组、又在收之前过继给 launchd 的进程，例如 kernel 自己先死了，它用新会话起的后代就认不出了。守护者临时目录下
的套接字路径要短于 104 字节（估算约 87）。

在 macOS 上跑的：CI 用 GitHub 托管的 macOS 26 arm64 机器（``.github/workflows/ci.yml``，每次推到 main 与每个拉取请求），从仓库建页面
与分发物（先 sdist、再从 sdist 建 wheel），装进全新的环境，跑译本自己的测试：守护者一侧（kqueue 等退出、进程组加进程树的边界、CPU 单调、
工作目录）、kernel 一侧与守夜人（拉起时的环境、守护者与 kernel 两种先后、开机时守护者已经不在、不是组长不起），以及装好的 loommux 托管
一生（``test_life.py``：交格子、工作目录、看板读数、中断只打前台、重启、回收、守护者停下与被杀）。2026-12-10 第一次全绿：18 条，CPython
3.13.17（run 48554801690）。Linux 上按 Darwin 跑的类型检查守着它与原文的接口一致、它与它的测试只用 macOS 有的接口。它自己的测试在
``tests/platforms/macos``，带自己的 ``pytest.ini``，只在 macOS 上点名跑；门禁不收它们（:doc:`testing` 的“门禁”）。


## Windows：留好的口

选择处有它（``platforms/windows/``），接口的每一项都在，签名对得上，说明写 Windows 上要怎样，函数体说还没有译本。拉起 kernel 时
``enclose`` 说“loommux 还没有 Windows 的译本（loommux#029）”，kernel 对象记为没能启动、原因就是这一句，不在半路以 ``AttributeError`` 之类
失败。拉起路径上走在它前面的两样不能先说，照实测写成了 Windows 上的做法：``transport``（TCP）在 ``KernelProcess`` 的构造里，在监督的舱壁
之外，抛出会带倒整个监督；``hand_over``（交可继承的句柄）在日志管道开好以后、收管道的 ``try`` 之前，抛出会漏掉管道的两端。守护者开机时调
的 ``dump_stacks_on_request`` 什么都不做：守护者这一侧不因译本缺着起不来（它此刻起来就停，是下面上游的那一件）。kernel 一侧一项都走不到，
全说还没有译本。以后照下面这些实测写（数字与复现在 loommux#029）：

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

* 整套测试只在 Linux 上跑：它离不开只在工作台里的 testguards。macOS 上跑的是译本自己的测试与装 wheel 的冒烟。
* macOS 守得住的边界弱一档：进程组加进程树，不是 cgroup（见 :ref:`macOS 的译本`）。
* Windows 起不了 kernel。


## 考虑过、因何不取

**按能力探测。**“没有 ``/proc/self/cgroup`` 就不起守夜人”“唤醒描述符已经有人登记就跳过”“没有 fork 就不挂钩子”：这些判断在 Linux 上
永远不成立，却写在 Linux 的原文里，读的人要去想什么时候会没有。差异来自平台这一个事实，拆成能力就抄成了 N 份。

**没有 systemd 用户实例的 Linux 退到进程组。**同一个毛病：原文里多出一条在设计的 Linux 上不会走的路。照旧起不来，说出 systemd-run 的原话。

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
   * - Linux 是原文，别的平台是译本
     - OpenSSH Portable：OpenSSH 只为 OpenBSD 写，可移植版另有 ``openbsd-compat/``
     - 原文只为一个系统写，别处由一层补上，核心不为它们改
   * - 一处问平台，各份各自纯粹
     - CPython 的 ``os.path`` 在 ``os.py`` 里选 ``posixpath`` 或 ``ntpath``；``asyncio`` 选 ``unix_events`` 或 ``windows_events``；psutil 选
       ``_pslinux``、``_psosx``、``_pswindows``
     - 选一次，之后的代码只用选出的那一份
   * - 把“是哪个操作系统”藏进一个模块
     - David Parnas，“On the Criteria To Be Used in Decomposing Systems into Modules”（1972）
     - 一个模块藏住一个可能会变的设计决定
