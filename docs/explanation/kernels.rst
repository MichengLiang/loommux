# kernel 里的 Kernels：每一生知道自己是谁、守护者在哪

几个 Agent 在 kernel 里干活时，常要从手上的 kernel 再领一个：在旁边跑测试、跑一段长计算，或者去看另一个 Agent 的
kernel。loommux 0.4 的每个 kernel 里都有一个 ``loommux``，为的就是这件事。


## 约束

下面每一条都出自实测或源码，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - kernel 用守护者的解释器启动，同一个环境里有 Hypermorph 与 loommux。实测在 kernel 里写一格 ``Workbench.connect``，连回守护者就能领 kernel、交格子、等监视、看一眼。kernel 的环境里只有 ``JPY_PARENT_PID``，没有它的号与守护者的地址
     - kernel 里管别的 kernel 不缺能力，只缺两样事实；守护者拉起每一生时交给它
   * - 门由宿主开（``RuntimeServer``、``bench.serve``），宿主持有的应用拿到的只有 Runtime；WSL 里连没人听的回环端口要挂约 127 秒
     - 地址由宿主交给守护者，kernel 不猜
   * - kernel 里 import Hypermorph 的客户端（``Workbench`` 与 ``httpx``）要 166 毫秒，loommux 在 kernel 里的扩展 64 毫秒（实测）。``Workbench.connect`` 跨格子持有连接，取消只结束这一次等待
     - kernel 里的入口开机只放一个名字，第一次用时才导入、才连


## 推出的形状

这件事要的能力，loommux 早就有了。kernel 用守护者自己的解释器启动，同一个环境里有 Hypermorph 与 loommux
（:ref:`kernel 进程 <推出的形状::kernel 进程>`）；守护者的每一样公共能力经 Hypermorph 的句柄交出，在哪里都是同一份（:ref:`命令行：每一样公共能力一条命令`）。实测在 loommux 的一个 kernel 里写一格普通的 Python，``Workbench.connect`` 连回守护者，就能领另一个 kernel、
交格子、等监视、看一眼，醒来那一页自然套着里面那一页（:ref:`约束 <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪::约束>`）。kernel 不过是又一位客户端，与命令行一样。

kernel 缺的是两样它自己不知道的事实：守护者在哪，自己是几号。kernel 的环境里只有 ``JPY_PARENT_PID``。猜默认的
``127.0.0.1:8811``，只在守护者恰好开在那里时对，猜错了，WSL 里连一个没人听的回环端口要挂约 127 秒；署名照抄自己的
号，写错了也没人知道。两样都诞生在守护者那一侧：号在 ``create`` 时发出（:ref:`号与描述：地址不变，含义可改`），门开在哪个地址是宿主知道的事。所以要加的
只有一件事：**守护者拉起每一生时，把这两样交给它**，kernel 里再有一个开机就在、第一次用时才连的入口。

* 地址由宿主交给守护者。门是宿主开的（``RuntimeServer``、``bench.serve``），宿主持有的应用拿到的只有 Runtime，看不见门，
  所以 ``daemon`` 多一个参数 ``url``：kernel 里连回来的地址。``loommux serve`` 先绑好端口、再造应用，把自己的地址交
  进去；监听在通配地址（``0.0.0.0``、``::``）上时交对应的回环地址，kernel 与守护者总在同一台电脑上。IPython 里托管时
  先开门、再进入守护者，把门的地址绑进去（``partial(loommux.daemon, url=door.address)``）；不给就没有地址。地址与
  解释器、开机文件一样，是守护者此刻的一项常量事实，写在 ``daemon`` 对象上（字段 ``url``）。
* 守护者拉起与重启时把它们写进 kernel 的环境：``LOOMMUX_KERNEL`` 是号，``LOOMMUX_URL`` 是地址。号一生不变，写进环境
  不会过期；描述会改，所以不写进环境，要读去问 kernel 对象。没有地址时，从
  守护者自己的环境里继承来的 ``LOOMMUX_URL`` 也要去掉：守护者可能就开在另一个守护者的 kernel 里，留着它，孙辈就连到
  祖辈那里去了（loommux 0.4 的 ``launch.py`` 同样先删掉继承来的身份）。环境变量随这一生派生的进程继承下去，kernel 里起的
  命令行读的是同一份，没有地址时它同样不猜（:ref:`命令行 <命令行：每一样公共能力一条命令>`）。
* kernel 里的入口是扩展 ``loommux.in_kernel.kernels``，命名空间里多一个 ``Kernels``：``await Kernels.get("7/1")`` 取守护者
  目录里任何对象的句柄（kernel、``daemon``、``board``），``await Kernels.create("跑测试")`` 申请一个 kernel、交回它的
  句柄（号在句柄上），``Kernels.id`` 是自己的号，``await Kernels.set_description("…")`` 改自己的描述。句柄与观察者的函数
  还是原来那一套：``await loommux.cell(build, …)``、``await build.interrupt()``、``await build.set_description("…")``。
  ``create`` 的工作目录省略时取这个 kernel 此刻的工作目录，相对路径也按它解析：kernel 里
  写下的路径，说的是这个 kernel 所在的地方，守护者的工作目录对它没有意义。
* 名字开机就在，连接第一次用时才建。import Hypermorph 的客户端要 166 毫秒，loommux 在 kernel 里的扩展才 64 毫秒
  （:ref:`约束 <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪::约束>`）；开机就连，每个 kernel 都付这笔账、多一个线程，不用它的也一样。``loommux/__init__.py`` 的按需导入
  守的是同一条：守护者一侧的依赖不进每个 kernel 的开机。第一次 ``get`` 或 ``create`` 时，它用 ``Workbench.connect`` 连上
  （连接跨格子活着），只连一次，署名是这个 kernel 的号；连接池不读环境里的代理（``trust_env=False``），回环地址不该
  绕进代理。没有地址时这两个方法报错，说清守护者没有交出地址、托管时怎样给。

几件事的含义随之确定，都与 loommux 0.4 不同：

* **在一格里等另一个 kernel，这个 kernel 就是观察者。**它的主壳在这一格里忙着，与在格子里等任何东西一样。要它空着，
  就把等待登记成监视：``watches.start("build", loommux.cell(build, source));`` 这一格马上结束，交它的那次调用照样等这个监视；
  ``cell`` 交回的那一页是监视的返回值，进了监视的输出。格子只启动，一层套一层也成立。
* **中断这一格只是走开。**取消一次等待只结束观察（:ref:`等待属于观察者`），被等的 kernel 照常跑；要停下它，
  ``await build.interrupt()``。loommux 0.4 把中断转发给目标（``ForwardedInterrupt``）；这里不想等了与停下那一格是两件事
  （:ref:`命令行 <命令行：每一样公共能力一条命令>`）。
* **归不归自己，创建时说。**从 kernel 里领的 kernel 都是守护者的孩子，不在领它的那个 kernel 的 cgroup 里；不说组，它就是
  顶层的，不随领它的 kernel 回收。要它归自己、随自己回收，写 ``parent=Kernels.id``（:ref:`一组 kernel <一组 kernel：号就是组，回收带走子树>`）。loommux 0.4 让从
  主 kernel 里开的悄悄挂在它名下、随租约清扫回收；这里组是创建的人主动说的事实，“谁还在”由使用者自己声明（:ref:`在场 <在场：有人一直踩，就别收>`）。
* **对自己按按钮，没有另外的规矩。**``restart``、``recycle`` 立即返回，监督随后停下进程，这一格记为 ``lost``；给自己交
  一格，守卫照实说正在执行哪一格。

它与 :ref:`考虑过、因何不取 <看一眼：不走格子的一扇门::考虑过、因何不取>` 里的“在 kernel 里注入一个 Workbench”方向相反：那是 kernel 把自己的对象推出去给别人看，这里是
kernel 作为客户端去用守护者。

**以后：没有门的守护者。**IPython 里托管而不开门时，守护者没有地址可交，kernel 里的 ``Kernels`` 用不了。真有这种需要时，
守护者在自己的临时目录里听一个 Unix 套接字，借同一个 Runtime（``RuntimeServer`` 的 ``runtime_owner="external"``）：实测
命令一来一回 7 毫秒，门关以后再连 3.4 毫秒就被拒；目录本来就只有本账户进得去，守护者退出或被强杀时随它删掉。守护进程
与开着门的托管都有地址，所以这一次不做。


## 边界

* kernel 里的 ``Kernels`` 要守护者有地址：守护进程总有；IPython 里托管时先开门，再把门的地址绑给 ``daemon``
  （见 :ref:`kernel 里的 Kernels <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪>` 的“以后”）。门比守护者先关（门的局部关闭）时，kernel 里再连那个地址，在 WSL 里要挂约 127 秒才失败。


## 考虑过、因何不取

**像 loommux 0.4 那样注入一个同步的客户端。**同步的请求在格子里阻塞事件循环，所有监视随之停住（:ref:`约束 <loommux 的设计：为什么是这个形状::约束>` 第一行）；Hypermorph
的句柄本来就是异步的，顶层 ``await`` 照常。

**中断等待的那一格时，把中断转发给被等的 kernel（loommux 0.4 的 ``ForwardedInterrupt``）。**不想等了与停下那一格是两件事；
要停下，按它的 ``interrupt``。

**开机就连上守护者。**每个 kernel 多 166 毫秒与一个线程，不用它的也付。

**在 kernel 里默认连 ``127.0.0.1:8811``。**只在守护者恰好开在那里时对；猜错了，要么连上另一个守护者、命令落在别人的
kernel 上，要么在 WSL 里白挂约 127 秒。``Kernels`` 与 kernel 里起的命令行都不这样做。

**入口叫 ``loommux``、``kernels``、``client`` 或 ``daemon``。**叫 ``loommux``，一格 ``import loommux`` 就把它
换成模块；``kernels``、``client`` 太常见，与不叫 ``outputs`` 同一个理由；``daemon`` 已经是托管守护者的那个应用
（``loommux.daemon``），同一个词说两样东西。``Kernels`` 与 ``In``、``Out``、``Outputs`` 一族：命名空间给的、大写开头的容器。

**放进开机文件。**开机文件是托管的人给 kernel 挑的环境（体征这样的工具）；``Kernels`` 是 loommux 自己的一部分，与
监视登记处、``Outputs`` 一样作为扩展加载。

**守护者在 Jupyter 的通道上（旁路消息）回答 kernel 的请求。**那要在 iopub 上再造一套请求、回答与观察；Hypermorph 的协议
与句柄已经是这一套。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 守护者把名字与地址写进 kernel 的环境
     - loommux 0.4 的 ``KernelIdentity``（``identity.py``、``kernel/launch.py``）
     - 身份与控制地址随环境交给每个 kernel；先去掉继承来的同名变量
