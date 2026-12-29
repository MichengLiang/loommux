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
   * - 进程组、会话、父子关系，派生出的进程都换得掉（``start_new_session``、``setsid``、双重 fork 以后过继给 init）；cgroup 由子进程继承，这几样都换不掉它，cgroup v2 的 ``cgroup.kill`` 一次收掉其中全部进程。实测 jupyter_client 关 kernel（对进程组 SIGKILL）以后，这三种派生的进程都还活着
     - kernel 的每一生占一个 cgroup；这一生结束时对它写 ``cgroup.kill``
   * - cgroup 记着谁属于哪一组，不拦换组：同一个使用者的进程请 systemd 用户实例开一个新的临时 scope、把自己放进去，不要特权。新版 Chrome 启动
       约 0.13 秒后就这样做，之后 ``cgroup.kill`` 够不着它（2026-12-23 实测，loommux#064）
     - 自己请人搬走的，边界收不到；它多半有主人，主人来得及就会收它
   * - ``atexit``、写了没落盘的文件、kiteline 收它的 Node、shellwork 收它的作业、Puppeteer 关浏览器删 profile：每一样收场都要自己的进程还在才跑得到，
       SIGKILL 一样也不给（2026-12-23 实测，loommux#063）
     - 收掉以前先请它们停下
   * - 对 Python 进程，SIGTERM 是当场就死，``atexit`` 不跑；``shutdown_request`` 让 ipykernel 照常退出，``atexit`` 跑得到（实测）
     - 对 kernel 说 ``shutdown_request``；先对它说，它走了再对余下的说 SIGTERM
   * - ipykernel 7.4 答应 ``shutdown_request`` 以后先收自己进程组里的后代：反复发 SIGTERM，等到一个不剩才退出。被杀掉却没人收尸的一直算在内，kernel
       里一个普通的 ``Popen`` 就这样，一轮信号要等 14 秒，``atexit`` 一直轮不到（2026-12-23 实测，读码）
     - 后代只有一个管的人：在 kernel 里换掉它这一段，只发一次、不等，余下的由守护者照边界收。上游知道（ipykernel#1601），修复在
       https://github.com/ipython/ipykernel/pull/1607 ：合并、发版以后，这一行改成“上游也不再等没人收尸的”；换掉的那一段照样留着，监视与前台
       那一格要在它里面等
   * - ``shutdown_request`` 在控制线程上当场就办：前台那一格刚被打断、回执还没发出，送回执的线程先停了，守护者的标准错误里就多出上百行回溯（实测）
     - kernel 停下各条线程以前，等前台那一格收完尾
   * - ipykernel 7.4 一答应 ``shutdown_request`` 就设 ``exit_now``，0.1 秒以后停下主循环，不等别的（读码）。监视的 ``finally``、收到打断还要收拾一会儿的
       异步格子，都在主循环上：要 0.5 秒的，两样都没跑完（2026-12-23 实测）
     - 在 kernel 里换掉它答应的那一步，收完尾才设
   * - 前台一格占着主线程时，``shutdown_request`` 要等它跑完；空闲的 kernel 不理 SIGINT（实测）
     - 先打断，不必问它忙不忙
   * - 吞掉中断的一格、卡在子壳里的一眼、一个不结束的普通线程，都让 kernel 退不掉（实测，等 3 秒都没走）
     - 等有上界，期限一到照旧强收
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

kernel 用守护者自己的解释器启动（与守护者同一个环境），从守护者启动时留下的那一份代码起（:ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`）。它的入口
``loommux/in_kernel/launch.py`` 照自己手上的清单加载 kernel 里的扩展：水电（记录器、守夜人、补回执、唤醒……）在前，生来就有的能力
（:ref:`生来就有的能力：prelude`）在后；接着执行守护者的开机文件。环境里多两个变量，这个 kernel 的号与守护者的
地址（:ref:`kernel 里的 Kernels <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪>`）。进程的通信套接字、连接文件与这一生的历史库放在守护者自己的
临时目录里，一个 kernel 一个子目录，不落进谁的当前目录。kernel 进程自己退出时，pidfd 当场让监督知道：kernel 对象变成 ``dead``，正在跑的格子与监视记为 ``lost``，
观察它的人随之醒来。

重启不用 jupyter_client 的 ``restart_kernel``：它在一次调用里杀掉旧进程、起新进程，启动参数不变，新一生会打开旧一生
的历史库接着写。所以正常重启是两步：停下旧的一生（先道别，再收边界、停进程、删掉历史库），再用同一份连接信息起新的一生。
先收这一生、再停进程的缘故在 :ref:`这一生的边界`：Linux 上两种先后的结果一样，cgroup 不随父子关系变。

启动失败后再重启不同。启动失败时还不知道使用者会重试还是回收，守护者先把这次的资源收完，包括进程创建前就可能写好的连接文件。
完整收尾会销毁管理器的 ZeroMQ 上下文。若只换客户端，下次进程虽然起来了，管理器却无法再开控制通道。因此完整收尾后管理器也随之释放，
下一次拉起重新建立，kernel 的号不变。失败时怎样交代这一次走到了哪里，见 :ref:`没能启动时只报一次`。

守护者连着 kernel 的客户端也属于这一生：这一生结束时关掉，新的一生另建一个。连接信息是同一份，沿用旧的那个也连得上，可它的通道里会留着上一生
没人读走的消息。``wait_for_ready`` 每等不到就再问一次 ``kernel_info``，起得慢的一生因此有多出来的回答；它认回答只看种类，不看是谁问的。平时
读者把它们读走；读者坏过的那一台没有人读，重启时当场读到上一生的回答，以为已经就绪，子壳申请发得太早，撞上 ipykernel 启动时还没备好的那一刻
（control 通道已经在收，``ShellChannelThread.manager`` 还没由主线程建好），没有回答，等满 30 秒才失败（loommux#060）。算就绪，凭的只能是
新的一生自己的回答，所以通道与这一生同寿命，不去旧通道里一条条清。


### 一生一个 cgroup

回收一个 kernel，收的是它派生的全部进程。日常开发里，格子与监视会起开发服务器、测试、浏览器，它们又起别的进程。
jupyter_client 关 kernel 时对 kernel 的进程组发 SIGKILL；可开发服务器与任务托管工具为了能整组管理自己的任务，常把
任务放进新的会话（``start_new_session``），双重 fork 出来的进程还会过继给 init。实测这三种派生的进程在回收以后都
还活着。进程组、会话、父子关系，派生出的进程都换得掉；cgroup 跟着派生走，换这几样都不影响它，要自己请 systemd 搬才离得开
（:ref:`边界 <kernel 的一生：拉起、边界与收尾::边界>`）。systemd 收一个服务的全部进程（``KillMode=control-group``）靠的就是它。

所以 kernel 的每一生（每次拉起与重启）占一个 cgroup。守护者用 ``systemd-run --user --scope`` 启动 kernel：systemd 把它
放进用户实例委派给使用者的子树里一个新的 scope，再 exec 成 kernel，进程号不变。这一生结束时（重启前的旧一生、回收、
守护者退出），守护者先请里面的停下（:ref:`收掉以前先道别`），再对它写 ``cgroup.kill``，还在的进程全部收到 SIGKILL，scope 随之由 systemd 收走。

拉起到一半就要收时（开机文件超时、按了回收、守护者在这时退出），这一生还没记下，守护者先等 systemd-run 把 kernel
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


### 收掉以前先道别

边界保证一个不剩，却不管它们走得体不体面。kernel 里用的每一样都备好了收场，而且收的次序只有它们自己知道：kernel 退出时，shellwork 先请它的作业
停下，kiteline 让它的 Node 退出，Node 里的 Puppeteer 关掉浏览器、删掉 profile，文件写完缓冲里剩下的字。这一条链从上往下，上一环还在，下一环才有人收。
SIGKILL 同时打到全部，一环也不跑。

所以重启、回收与守护者退出，收边界以前先道别，次序照这条链：

1. **打断**前台那一格：不打断，kernel 要等它跑完才理下一句。空闲的 kernel 不理会，所以不必先问忙不忙。
2. **请 kernel 退出**：在 control 通道上发 ``shutdown_request``，等它的进程退出，至多 3 秒（``LEAVE_SECONDS``）。kernel 那一侧由 ``lifeline`` 扩展接应，
   停下主循环与各条线程以前依次做三件：等前台那一格收完尾；等登记过的收场一样样做完；给自己进程组里的后代发一次 SIGTERM，不等它们。登记收场的是能力自己
   （``lifeline.before_leaving``，:ref:`能力认识水电，水电不认识能力`），眼下只有 ``watches``：取消还在跑的监视，等它们的 ``finally`` 跑完。
3. **请余下的停下**：边界里还在的，除了 kernel 与守夜人，都收到 SIGTERM，等它们走完，至多 1 秒（``FOLLOW_SECONDS``）。kernel 走了还留着的，是没有主人
   替它收的（自己开会话的 ``Popen``），或者主人没来得及。
4. **收边界**，照旧。前三步成没成都走到这里：道别是礼数，一个不剩是承诺。

每一步对谁说，都有讲究：

* 先对 kernel 说、再对余下的说。整组一起收到 SIGTERM 时，kernel 当场就死，``atexit`` 与没写完的字都没了（loommux#063 的表）。
* 给后代的那一次 SIGTERM 不能省。Python 退出时先等普通线程与线程池，线程里常常正等着一个子进程（``await asyncio.to_thread(subprocess.run, …)``）：
  子进程不走，线程不完，``atexit`` 就轮不到。也不能照 ipykernel 原来的做法等它们一个不剩：没人收尸的一直算在内。
* 第 3 步不对 kernel 发。它等满了期限还没走，多半正等着某个后代；后代一走，它在这一秒里还来得及跑 ``atexit``。对它发 SIGTERM，它当场就死，与强收无异。
* 第 3 步不对守夜人发，数“还剩几个”时也不算它。它要守到 ``cgroup.kill`` 的那一刻：这中间守护者若被杀，收这一生的只有它。它的号由 kernel 起它时
  写在这一生的目录里，守护者照着认。

3 秒容得下里面最久的一种：几根被同步代码占住的 kiteline 线共用约 2 秒。平时用不到：2026-12-23 量，空的 kernel 0.11 秒走完；一个 kiteline 里的
Chrome、一个 Playwright、一个 shellwork 作业、一个自开会话的与一个普通的 ``Popen`` 都在时，一共 0.55 秒，前台正忙时 0.6 秒。只有不听劝的等得到期限，
合起来 4 秒。

等着这一台的人不用等道别：没跑完的格子、一眼与监视在按下重启、回收的那一刻就记为 ``lost``，他们当场醒来。道别时的输出没有人看，读者已经撤下。

只对就绪过、还活着的 kernel 说第 1、2 步。自己退出了的（``dead``）从第 3 步起；拉起到一半的直接收，里面还没有谁有东西要收，开机文件却可能要跑很久，所以
按了回收就不再等它就绪。守护者自己在一台
kernel 上出错时（:ref:`一台出错，只淹这一台`）照旧当场杀掉它的进程，派生的留到重启或回收，那时从第 3 步起。

收完记一条日志（``kernel.ended``）：是第几次拉起的那一生，请过以后 kernel 自己走没走、强收时还剩几个、一共多久。总是等满期限的 kernel，复盘时看得出来。

**几台一起收，不排队。**一组 kernel 里，父亲一开始回收，它的孩子就跟着开始，不等父亲走完：每一层都等满期限时，排着队三层要 9.1 秒（2026-12-23 实测），一起收只要一层的。

**守护者退出，就是把每一台都回收。**停下的请求到了，先把每一台记成回收中、不再受理新的申请，再等它们各自道别、收完，走的是同一条路，不靠取消来收。
取消分不出“该收尾了”与“别收尾了”：靠取消，正道别到一半的那一台会被当场掐断，最该体面的时候反而最不体面；收尾的几秒里门还开着，交进来的格子也
没有人跑。

**第二次停下的请求，才打断道别**：还在等的都不等了，直接收边界（:ref:`守护者是一个宿主持有的应用` 的“催它快走”）。催的人说的是“别客气了”，不是
“别收了”，所以边界照收。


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
子目录（套接字、连接文件、历史库），外层没有别的一生、只剩守护者给 kernel 留的代码时也删掉，再对这一生的 cgroup 写 ``cgroup.kill``。守夜人自己也在
这个 cgroup 里，所以删目录在先。

守夜人随这一生生灭：重启、回收、守护者正常退出时，守护者写的 ``cgroup.kill`` 连它一起收掉，道别时不打扰它（:ref:`收掉以前先道别`），新的一生再起新的；kernel
自己死了，它还在，守着 ``dead`` 的那一生。它是一个只用标准库的 Python 进程（``python -I -S``），约 12 MiB，算在看板
那一行的内存里：它确实是这一生的一部分。

ipykernel 自己也有一个盯着父进程的线程（``ParentPollerUnix``）：它有上面那个竞态，察觉了也只让 kernel 自己退出。
守夜人起来以后，扩展把它关掉（``app.poller = None``；它要到 ``start()`` 才启动），同一件事只有一个管的人；ipykernel 退出时收后代、停主循环的那两步，这时
也一起换掉（:ref:`收掉以前先道别`）。核对没过、守夜人没拉起来时，扩展什么都不改，几样照旧，两边都不会落空。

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
* 自己请 systemd 搬走的进程，边界收不到，看板也不算它的内存。道别时主人收得掉它：Puppeteer 的 Chrome 就是这样。主人没来得及的（守护者被 SIGKILL、
  kernel 崩溃、等满了期限）会留下，要它自己知道主人没了：浏览器走管道，管道断了就退出（browsework#013）。
* 监视里吞掉取消、``finally`` 里又等很久的，等到第 2 步的期限为止。
* 守夜人收这一生时不道别，直接写 ``cgroup.kill``：守护者已经不在，没有人能对 kernel 说 ``shutdown_request``。
* 刚开始长睡就收，偶尔叫不醒：中断恰好落在 Python 查过信号、还没进 ``sleep`` 的那一刻，这一觉要睡满，等满第 2 步的 3 秒再强收，``atexit`` 轮不到。
  隔一会儿再打断一次能补上，却会打断正在“收到中断、保存现场”的格子，没有这样做。
* 进程树那种边界的守夜人随 kernel 一起走（:ref:`进程树在 Linux 上`）：第 3 步那至多 1 秒里守护者被杀，剩下的没有人收。
* 以 root 跑着的（``sudo`` 起的）收不到我们的信号，SIGTERM 与 ``cgroup.kill`` 之间只有后者管得到它：不道别，照收。
* 一眼卡在子壳里时，kernel 的 ``atexit`` 跑得到，进程却退不掉，重启它要等满第 2 步的 3 秒。


## 考虑过、因何不取

**回收时遍历 kernel 的进程树，逐个杀。**双重 fork 出来的进程已经过继给 init，不在树里（实测）；遍历的同时还可能
有新的进程冒出来。cgroup 是 Linux 给出的那条边界，一次写入就收完。

**连搬走的也收：写 ``cgroup.kill`` 以前先走一遍进程树，在别的 cgroup 里的后代一起杀。**有的是使用者特意请 systemd 放出去、要它活得比这一生久的
（``systemd-run --user``），从树上分不出是哪一种。道别以后，剩下的只是主人来不及收的那些。

**道别时整组先收到 SIGTERM。**最快，0.23 秒，却让 kernel 当场就死，它自己的收场一样也不跑（实测）。

**交给 jupyter_client 的 ``shutdown_kernel(now=False)``。**它也是打断、请退出、SIGTERM、SIGKILL 这四步，可它的信号只到 kernel 的进程组，不认得这一生的
边界；它等到的一刻就收了尸，进程号随即可能换人，进程树还要拿它认成员（:ref:`这一生的边界`）。取它的次序，不用它的实现。

**给 kernel 装一个 SIGTERM 的处理，让它收到就照常退出，三步并成一步。**Python 的信号处理要等主线程回到字节码才跑，卡在 C 里的照样要期限；还要多管
一样 kernel 里的东西，省下的只是一条现成的协议消息。

**给 ``restart`` 与 ``recycle`` 一个“立刻强收”的参数。**最多省下 4 秒，只在不听劝时。多一个参数，每一扇门、每一份说明都要多说一遍，读的人每次都要
想一想该不该写它。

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
   * - 收掉以前先道别
     - jupyter_client 的 ``shutdown_kernel``；systemd 的 ``TimeoutStopSec``
     - 先打断、再请退出、再逐级加重的次序；等有上界，到点强收
   * - 守护者不在了，这一生随之结束
     - Erlang 的 ``link``（与 ``monitor`` 相对）
     - 连着的一方退出，另一方随之退出；这里由这一生里的守夜人执行
