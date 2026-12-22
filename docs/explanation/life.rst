# kernel 的一生：拉起、边界与收尾

kernel 的每一次拉起与重启是一生。这一篇说这一生的进程怎样起，它派生的进程以什么为界、怎样一次收掉，守护者来不及收尾时谁来收。
这一篇写的是原文：Linux 的设施，systemd 的 scope。没有 systemd 用户实例的 Linux、macOS 与 Windows 上怎样译，见 :ref:`平台：两个方向，各有原文与译本`。


## 约束

下面每一条都出自实测或源码，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - jupyter_client 的 ``restart_kernel`` 在一次调用里杀掉旧进程、起新进程，启动参数不变
     - 重启拆成两步：停下旧的一生（收 cgroup、删历史），再起新的一生；新一生不会打开旧一生的历史
   * - Linux 上可以用 pidfd 等一个进程退出
     - kernel 进程自己退出（崩溃、被内核杀掉、``os._exit``）能被当场发现，不必轮询
   * - jupyter_client 的心跳通道是一条线程：``stop()`` 落在它第一次建 socket 的途中时，线程把 ``_running`` 改回 True、空转重建 socket，撞满 1023 个以线程异常退出（loommux#007，实测；https://github.com/jupyter/jupyter_client/issues/1167）；客户端由 manager 建时，问死活问的是 manager 的进程，不看心跳
     - 不起心跳通道（``start_channels(hb=False)``）：死活由读者、一生的 cgroup 与守夜人看
   * - IPython 支持开机执行文件（``exec_files``），重启后会再执行一遍；workbench 的体征（``.aktant/vitals``）就是这样成为每个 kernel 里的环境的
     - 环境由开机文件提供，守护者只负责把文件交给每个 kernel
   * - 进程组、会话、父子关系，派生出的进程都换得掉（``start_new_session``、``setsid``、双重 fork 以后过继给 init）；cgroup 由子进程继承，没有特权出不去，cgroup v2 的 ``cgroup.kill`` 一次收掉其中全部进程。实测 jupyter_client 关 kernel（对进程组 SIGKILL）以后，这三种派生的进程都还活着
     - kernel 的每一生占一个 cgroup；这一生结束时对它写 ``cgroup.kill``
   * - 守护者托在 IPython 里时，所在的 cgroup（``/non-systemd``）归 root；systemd 用户实例的委派子树归使用者。``systemd-run --user --scope`` 让 systemd 把命令放进这棵子树里一个新的 scope，再 exec 它，进程号不变；实测启动时间无差
     - kernel 经 ``systemd-run --user --scope`` 启动；守护者要求 systemd 用户实例在运行，``serve`` 在绑端口之前核对（:ref:`用哪一种边界：部署的人说，serve 核对`）
   * - scope 空了，systemd 随时收走它的目录。目录已经不在，打开里面的文件是 ``FileNotFoundError``；打开以后才被收走，读与写都是 ``ENODEV``（``OSError``，2026-12-14 实测 ``memory.current``、``memory.stat``、``cpu.stat`` 与 ``cgroup.kill``）
     - 读数与收这一生，两种都当作“已经收走了”
   * - systemd-run 与 systemd 握手的那几毫秒里被 SIGKILL、又没被立刻回收，留下的 scope 是空的却一直“running”，``--collect`` 不起作用（实测 systemd 255.4：杀在启动后 5–20 毫秒、0.3 秒后才回收，每次都留；杀后立刻回收、或 scope 建好以后写 ``cgroup.kill``，几十次一个不留；loommux#004）
     - 拉起到一半就收时，先等 kernel 进了自己的 scope 再收
   * - 守护者会在来不及收尾时消失：进程被 SIGKILL；托在 IPython 里时，宿主不经 ``bench.aclose()`` 退出（重启宿主 kernel 就是这样），Workbench 收不收它托管的应用看垃圾回收赶不赶得上（实测 5 次收 3 次，``bench`` 被别处引用着就一次不收；Hypermorph#126）。实测这几种情形，每一生派生的进程、它们的 scope 与守护者的临时目录全部留下
     - 每一生要有一条不靠守护者的收尾
   * - ipykernel 的父进程轮询（``ParentPollerUnix``）到 ``IPKernelApp.start()`` 才取父进程号，与 ``JPY_PARENT_PID`` 不符就只认“父进程变成 1 号进程”；systemd 用户实例与 WSL 的 ``/init`` 是 subreaper，孤儿过继给它们，不给 1 号进程。实测守护者死在 kernel 启动期间，这个 kernel 一直活着（https://github.com/ipython/ipykernel/issues/1605）；轮询察觉了，也只让 kernel 自己退出，不收这一生派生的进程
     - 这一生的收尾不交给它；接手以后关掉它，同一件事只有一个管的人
   * - 孤儿过继是永久的：``os.getppid()`` 一旦不再是某个进程，就再也不会是它。先 ``os.pidfd_open`` 守护者，再核对父进程仍是守护者，这个 pidfd 就指向活着的守护者，不会撞上被复用的进程号；守护者退出时 pidfd 变得可读
     - kernel 开机时核对守护者还在，没有竞态；之后等 pidfd，不轮询、不猜
   * - ipykernel 在 ``initialize()`` 里建父进程轮询、加载扩展、执行开机文件，到 ``start()`` 才启动轮询线程。``--IPKernelApp.parent_handle=0`` 也能关掉它，可没有父进程号时 kernel 会把连接信息打到标准输出（``log_connection_info``）
     - 扩展里把 ``app.poller`` 设为 None，它就不启动
   * - kernel 进程自己会先死（崩溃、被 OOM 杀掉、``os._exit``），它派生的进程还留在这一生的 cgroup 里（:ref:`一生一个 cgroup`）。实测把盯着守护者的做成 kernel 里的一个线程，守护者被 SIGKILL 以后，``dead`` 的那一生留下的进程、scope 与目录都还在
     - 盯着守护者的是这一生 scope 里一个单独的进程，不住在 kernel 进程里


## 推出的形状

### kernel 进程

kernel 用守护者自己的解释器启动（与守护者同一个环境），加载监视登记处、唤醒、开头钩子里的中断、补回执、一眼的值不记下、一眼自己的分号、历史的记录与
``Out``、守夜人、格子头的转换、不剥提示符、环境的话的来源与连回守护者的 ``Kernels``（``--ext loommux.in_kernel.watches``、
``loommux.in_kernel.wakeup``、``loommux.in_kernel.interrupt``、``loommux.in_kernel.reply``、``loommux.in_kernel.underscore``、``loommux.in_kernel.quiet``、``loommux.in_kernel.history``、``loommux.in_kernel.lifeline``、``loommux.in_kernel.header``、
``loommux.in_kernel.verbatim``、``loommux.in_kernel.sideband``、``loommux.in_kernel.kernels``）、生来就有的能力（``loommux.in_kernel.prelude``
里一样一个扩展，:ref:`生来就有的能力：prelude`）以及守护者的开机文件；环境里多两个变量，这个 kernel 的号与守护者的
地址（:ref:`kernel 里的 Kernels <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪>`）。进程的通信套接字、连接文件与这一生的历史库放在守护者自己的
临时目录里，一个 kernel 一个子目录，不落进谁的当前目录。kernel 进程自己退出时，pidfd 当场让监督知道：kernel 对象变成 ``dead``，正在跑的格子与监视记为 ``lost``，
观察它的人随之醒来。

重启不用 jupyter_client 的 ``restart_kernel``：它在一次调用里杀掉旧进程、起新进程，启动参数不变，新一生会打开旧一生
的历史库接着写。所以重启是两步：停下旧的一生（写 ``cgroup.kill``、停进程、删掉历史库），再用同一份连接信息起新的一生。
先收这一生、再停进程的缘故在 :ref:`这一生的边界`：Linux 上两种先后的结果一样，cgroup 不随父子关系变。

守护者连着 kernel 的客户端也属于这一生：这一生结束时关掉，新的一生另建一个。连接信息是同一份，沿用旧的那个也连得上，可它的通道里会留着上一生
没人读走的消息。``wait_for_ready`` 每等不到就再问一次 ``kernel_info``，起得慢的一生因此有多出来的回答；它认回答只看种类，不看是谁问的。平时
读者把它们读走；读者坏过的那一台没有人读，重启时当场读到上一生的回答，以为已经就绪，子壳申请发得太早，撞上 ipykernel 启动时还没备好的那一刻
（control 通道已经在收，``ShellChannelThread.manager`` 还没由主线程建好），没有回答，等满 30 秒才失败（loommux#060）。算就绪，凭的只能是
新的一生自己的回答，所以通道与这一生同寿命，不去旧通道里一条条清。


### 一生一个 cgroup

回收一个 kernel，收的是它派生的全部进程。日常开发里，格子与监视会起开发服务器、测试、浏览器，它们又起别的进程。
jupyter_client 关 kernel 时对 kernel 的进程组发 SIGKILL；可开发服务器与任务托管工具为了能整组管理自己的任务，常把
任务放进新的会话（``start_new_session``），双重 fork 出来的进程还会过继给 init。实测这三种派生的进程在回收以后都
还活着。进程组、会话、父子关系，派生出的进程都换得掉；Linux 里换不掉的是 cgroup：子进程继承所在的 cgroup，没有
特权出不去。systemd 收一个服务的全部进程（``KillMode=control-group``）靠的就是它。

所以 kernel 的每一生（每次拉起与重启）占一个 cgroup。守护者用 ``systemd-run --user --scope`` 启动 kernel：systemd 把它
放进用户实例委派给使用者的子树里一个新的 scope，再 exec 成 kernel，进程号不变。这一生结束时（重启前的旧一生、回收、
守护者退出），守护者对它写 ``cgroup.kill``，里面的进程全部收到 SIGKILL，scope 随之由 systemd 收走。

拉起到一半就要收时（开机文件超时、拉起被取消、守护者在这时退出），这一生还没记下，守护者先等 systemd-run 把 kernel
搬进它的 scope，再照常收。不能在握手时杀它：jupyter_client 停 kernel 是对进程号发 SIGKILL，过一会儿才回收，这中间
systemd-run 是一具僵尸。实测在这个窗口里被杀的 systemd-run 留下一个空的、一直“running”的 scope（loommux#004，
:ref:`约束 <kernel 的一生：拉起、边界与收尾::约束>`）；推断是 systemd 把僵尸的进程号照样搬进了新 scope，这个 cgroup 从没有过进程，等的“变空”就永远不来。等它进了
scope，cgroup 是从有进程变空的，systemd 照常收走。握手只要几毫秒；等待有上界，systemd 卡住时照旧停下进程。看它退没退出
用 ``waitid`` 的 ``WNOWAIT``：只看不收，收了 jupyter_client 就收不到这个进程。

kernel 进程自己退出（``dead``）时不收：那一生什么时候结束，由领它的人用重启或回收决定；这之间它留下的进程照样
记在看板上。

守护者自己开不了这个 cgroup：托在 IPython 里时，它所在的 cgroup 归 root，不能在下面开子 cgroup，也不能把进程搬到
别处；用户实例的委派子树归使用者，搬进去由 systemd 做。scope 是一次性的，与 kernel 的一生同生同灭，由守护者建、
守护者收；它不是常驻的服务，不装任何东西。


### 守护者不在了，这一生自己收掉

上面几节的收尾都由守护者做：重启前、回收时、守护者退出时，它写 ``cgroup.kill``、停下 kernel、删掉这一生的目录。
守护者也会来不及做：进程被 SIGKILL；托在 IPython 里时，宿主不经 ``bench.aclose()`` 退出（重启宿主 kernel 就是这样），
Workbench 收不收它托管的应用要看垃圾回收赶不赶得上（Hypermorph#126）。实测这几种情形，每一生派生的进程、它们的 scope
与守护者的临时目录全部留下；守护者死在某个 kernel 启动期间时，那个 kernel 本身也一直活着（:ref:`约束 <kernel 的一生：拉起、边界与收尾::约束>`，
https://github.com/ipython/ipykernel/issues/1605）。

守护者已经不在，收尾只能由这一生自己做；这时也没有领它的人能重启或回收，所以 ``dead`` 的那一生同样由它自己收。
要做的两件事：知道守护者不在了，然后收掉这一生。

怎样知道。守护者就是 kernel 的父进程（``systemd-run --scope`` exec 成 kernel，父进程不变），它什么时候退出，操作系统
确切知道，不必猜。kernel 开机时打开守护者的 pidfd，再核对父进程仍是守护者：孤儿过继是永久的，核对成立，pidfd 就指向
活着的守护者；不成立，守护者在 kernel 启动期间已经不在，当场收掉这一生。之后等这个 pidfd 变得可读。守护者看 kernel
自己退出用的也是 pidfd（:ref:`kernel 进程 <推出的形状::kernel 进程>`）：两边互相看着，用的是同一个办法。

谁来等。kernel 进程自己会先死，它派生的进程仍在这一生里，所以等的不能是 kernel 里的一个线程（:ref:`约束 <kernel 的一生：拉起、边界与收尾::约束>`）。每个 kernel
开机时加载 ``loommux.in_kernel.lifeline``：它核对完守护者，在这一生的 scope 里拉起一个守夜人进程，把 pidfd 交给它。守夜人
在自己的会话里，中断与对进程组发的信号都打不到它；它只做一件事：等守护者退出，然后删掉这一生在守护者临时目录里的
子目录（套接字、连接文件、历史库），外层临时目录空了也删掉，再对这一生的 cgroup 写 ``cgroup.kill``。守夜人自己也在
这个 cgroup 里，所以删目录在先。

守夜人随这一生生灭：重启、回收、守护者正常退出时，守护者写的 ``cgroup.kill`` 连它一起收掉，新的一生再起新的；kernel
自己死了，它还在，守着 ``dead`` 的那一生。它是一个只用标准库的 Python 进程（``python -I -S``），约 12 MiB，算在看板
那一行的内存里：它确实是这一生的一部分。

ipykernel 自己也有一个盯着父进程的线程（``ParentPollerUnix``）：它有上面那个竞态，察觉了也只让 kernel 自己退出。
守夜人起来以后，扩展把它关掉（``app.poller = None``；它要到 ``start()`` 才启动），同一件事只有一个管的人。核对没过、
守夜人没拉起来时，扩展什么都不改，轮询照旧，两边都不会落空。

收的是哪个 cgroup。kernel 读 ``/proc/self/cgroup``：这时 systemd-run 早已 exec 成 kernel，读到的就是这一生的 scope。
仍照守护者读这一生时的规则再守一层（:ref:`规格的“kernel 进程” <loommux 规格::kernel 进程>`）：它必须是一个 scope，且不是守护者的 cgroup；不是，就不起
守夜人。写错一个 cgroup，收掉的可能是终端、编辑器与它们周围的一切。

实测：守护者手上三个 kernel，一个正在执行一格，一个已经 ``dead``，一个还在启动，前两个各派生三个逃出进程组的进程。
守护进程被 SIGKILL、宿主 IPython 被 SIGKILL、宿主收到关机请求而 ``bench`` 被别处引用着或在引用环里，这几种情形下
进程、scope 与临时目录都不剩；``aclose`` 与 SIGTERM 照旧。


## 边界

* 守护者来不及收尾时（被 SIGKILL、宿主不经 ``aclose`` 退出），每一生由自己的守夜人收掉（见 :ref:`守护者不在了，这一生自己收掉`）。
  守夜人自己被杀掉时没有后路：那一生留到有人用 ``systemctl --user stop`` 收它的 scope，守护者的临时
  目录手动删掉。
* 每一生多一个守夜人进程，约 12 MiB，算在看板那一行的内存里。


## 考虑过、因何不取

**回收时遍历 kernel 的进程树，逐个杀。**双重 fork 出来的进程已经过继给 init，不在树里（实测）；遍历的同时还可能
有新的进程冒出来。cgroup 是 Linux 给出的那条边界，一次写入就收完。

**守护者与 kernel 之间保持心跳，kernel 过期就收掉自己。**心跳与租约用在看不见对方死没死的地方：隔着网络，没有回音可能
是死了，也可能只是太忙。守护者是 kernel 的父进程，它退出与否操作系统确切知道。心跳要猜，猜就会错：守护者托在 IPython
里时住在 Workbench 的线程上，宿主的主线程在一次握着 GIL 的 C 调用里时心跳发不出去，期限一到，所有 kernel 会收掉使用者
正在跑的东西，而守护者还活着；期限定长了少误判，守护者真死了以后留下的东西又要多挂那么久。

**由 kernel 里的一个线程盯着守护者。**kernel 自己先死时，这个线程随它一起没了，``dead`` 的那一生就没人管（实测）。

**``PR_SET_PDEATHSIG``（父进程退出时内核给子进程发信号）。**它认的是 fork 出子进程的那个线程，不是父进程：守护者托在
IPython 里时，kernel 由 Workbench 的事件循环线程拉起，那个线程一退出信号就来了。它要在 exec 之前设，jupyter_client
没给这个口子；它有同样的启动竞态，也只打到 kernel 一个进程。

**让 systemd 把 scope 绑在守护者上（``BindsTo=``）。**守护者得先是一个 systemd 单元；它不装成服务（:ref:`一生一个 cgroup`）。

**守护者下次启动时扫掉上一次留下的 scope。**留下的进程要一直挂到守护者再启动，而它可能不再启动；它也认不出哪些
scope 的守护者确实已经不在。

**等 ipykernel 修好父进程轮询的竞态。**修好了，kernel 自己会退出，可它派生的进程与 ``dead`` 的那一生照样没人收。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 一生一个 cgroup
     - systemd 的 ``KillMode=control-group``
     - 一份资源的全部进程以 cgroup 为界，一次收掉
   * - 守护者不在了，这一生随之结束
     - Erlang 的 ``link``（与 ``monitor`` 相对）
     - 连着的一方退出，另一方随之退出；这里由这一生里的守夜人执行
