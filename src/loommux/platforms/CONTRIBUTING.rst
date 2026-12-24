# 在 platforms 里干活

这个文件夹是 loommux 向操作系统要东西的唯一地方。这一篇给要在这里动手的人：改原文、写一份译本、填 loommux#049 里记着的坑。为什么是这个
形状，在 :ref:`平台：两个方向，各有原文与译本`；命令、写法与提交照项目根的 :ref:`贡献指南`，这里只写这个文件夹自己的。


## 先读什么

动手之前整篇读 :ref:`平台：两个方向，各有原文与译本`：两个方向、选择处、核对与“考虑过、因何不取”。改边界之前再读 :ref:`kernel 的一生：拉起、边界与收尾`，
原文的一生（scope、守夜人、为什么先收边界再停进程）都在那里。


## 这里有什么

.. list-table::
   :header-rows: 1
   :widths: 28 16 56

   * - 路径
     - 方向
     - 写什么
   * - ``keeper.py``、``in_kernel.py``
     - 两个都是
     - 接口与选择：:class:`loommux.platforms.keeper.Keeper`、:class:`loommux.platforms.keeper.Enclosure`、:class:`loommux.platforms.keeper.Boundary`
       与 ``native``、``enclosures``、:func:`loommux.platforms.keeper.enclosure`；kernel 一侧 :class:`loommux.platforms.in_kernel.InKernel`、
       :class:`loommux.platforms.in_kernel.Guard` 与 ``native``、``guards``。全项目只有这两处问 ``sys.platform``
   * - ``__init__.py``
     - 两侧共用
     - ``WARDEN_FILE``：守夜人留号的文件，kernel 那一侧写，守护者那一侧读
   * - ``linux/``、``macos/``、``windows/``
     - 设施
     - 等进程退出、中断与杀、工作目录、通信、交日志管道、要栈、下限；kernel 里的拉起时的环境、fork 钩子、日志写端、唤醒。``linux/`` 是原文
   * - ``systemd_scope/``
     - 边界
     - 原文：``systemd-run --user --scope``、``cgroup.kill``、守夜人 ``warden.py``
   * - ``process_tree/``
     - 边界
     - 进程组加进程树：``keeper.py`` 两个操作系统共用；``linux/``、``macos/`` 各有 kernel 一侧与守夜人
   * - ``job_object/``
     - 边界
     - Windows 的作业对象，留口

模块照用它的那个进程起名：``keeper`` 在守护者里跑，可以用 psutil；``in_kernel`` 在 kernel 里跑，``warden`` 以 ``python -I -S`` 单独跑，都只用标准库。
``pyproject.toml`` 的包方向合同按这几个名字管住它们，名字起错了合同就管不到。整个文件夹不导入 anyio、Jupyter 的库、Hypermorph 与 ``contract``，
也不写日志：要等的、要记的都交回调用方。


## 一样差异归哪里

撞上一台 loommux 起不来、或守不住的机器时，先照下面的顺序问，问到哪一条成立就停：

#. 升级或放开就能消失吗？解释器的构建缺一个函数（uv 的 CPython 3.13.6 没有 ``os.pidfd_open``）、某个库的旧版本有缺陷、沙箱的 seccomp 拦了一个
   系统调用。是，就是下限：在设施那一份的 ``unmet`` 里说出缺什么、换哪个、放行什么，``serve`` 在入口拒绝。不开译本，不在原文里写替身。
#. 在这个操作系统的每一台机器上都一样吗？是，归设施，改那个操作系统的那一份。
#. 同一个操作系统、换一台机器就可能不同，而且几样总是一起换（怎样把 kernel 围进去、怎样认出、怎样收掉与计量、守夜人怎样收）？是，归边界：
   要么现有的哪一种在那里开得起来，要么是一种新的边界。

拿不准是设施还是边界，就问：部署 loommux 的人，会不会在同一个操作系统的两台机器上做出不同的选择？会，就是边界。

不写能力探测（“没有某某就……”），也不在原文里写在原文的环境里永远不会走的路。用哪一种边界是部署的人在配置里说的，这里不替他猜。


## 加一种边界

照 ``process_tree`` 写。

#. 新开一个包，名字就是部署的人在配置里写的那个（``boundary = "<名字>"``），也是选择处两张表的键。
#. ``<名字>/keeper.py`` 实现 ``Enclosure`` 的四项（``enclose``、``boundary_of``、``settled``、``unstarted_reason``）与它交出的 ``Boundary``
   （道别用的 ``muster``、``ask``、``remaining``，与 ``reap``、``usage``；kernel 先走，靠父子关系认成员的要在 ``muster`` 里先记下，隔一会儿还会
   再点）。这几样调用方都放进线程；有一个成员发不动信号，不能碍着别的。开不起来的前提写进 ``unstarted_reason``，交回那个工具的原话：``serve`` 在入口靠它拒绝，拉起没等到就绪时 kernel
   对象的 ``error`` 也是它。
#. kernel 一侧实现 ``Guard`` 的 ``guard_life``：核对这一生确实在这种边界里，核对守护者还在，拉起守夜人，把它的进程号写进这一生的目录
   （``note_warden``）：道别时守护者照它放过守夜人。守夜人是一个独立的脚本，只用标准库，不导入 loommux。在各个操作系统上做法不同的那一半，分进 ``<名字>/linux/``、``<名字>/macos/``，像 ``process_tree`` 那样；Linux 上列进程读
   ``/proc``，不调 ``ps``。
#. 认进程、发信号不拿裸进程号或组号：进程被收尸以后，号就可能发给别人。每一处都问一句“我用这个号的那一刻，它被谁占着”，补上一招：占住不放
   （不收尸，或开一个 pidfd），带上代数（连同启动时刻一起认，开了 pidfd 再对一次），或者换一个不靠号的边界（cgroup、作业对象）。守护者一侧与守夜人
   各查一遍。号复用自然发生要等进程号绕完一圈；测试里要造，得写 ``/proc/sys/kernel/ns_last_pid``，它管整个 PID 命名空间怎样发号，只在测试
   自己的进程世界里写（用户命名空间里的 root 写得进）。每一处有没有补上，主要靠写的人守（:ref:`号是身份：被指着时不再发`）。测这条的测试照
   :ref:`会收进程的代码怎样测` 写：文件开头写 ``pytestmark = pytest.mark.own_world``，在自己的进程世界里跑；在里面也只对自己起的进程动手，
   要演“号属于别人”就换掉发信号的那一层。
#. 在 ``keeper.py`` 的 ``enclosures`` 与 ``in_kernel.py`` 的 ``guards`` 里登记，放进容得下它的那几个操作系统的分支；第一种是那个操作系统的原文，
   新的边界排在后面。
#. 类型检查与覆盖率：这一种在哪个操作系统上没有，就在那个操作系统那一遍里排除它。Linux 上没有的写进 ``pyproject.toml`` 的 basedpyright ``exclude``，
   同一份也写进覆盖率的 ``[tool.coverage.run] omit``（``test_platforms.py`` 核对两份一致）；macOS、Windows 上没有的写进
   ``tests/repository/test_platforms.py`` 的 ``_ELSEWHERE``。
#. 测试放 ``tests/platforms/``，照 ``test_process_tree.py`` 写：边界收得掉用新会话逃出进程组的后代，CPU 读数单调，守夜人在守护者先走、
   kernel 先走两种先后下各做对的事，开机时守护者已经不在就当场收，核对不过就不起守夜人；kernel 已经退出时，组里剩下的照样收，
   号已经换了主人的组不碰。起真守护进程的，照 ``test_process_tree_life.py``。
#. 文档：在 :ref:`平台：两个方向，各有原文与译本` 给它一节，写它是什么、在哪几个操作系统上、守不住什么（“不承诺的”）；规格里配置目录那一张表列出它的名字；
   ``contract/config.py`` 里 ``boundary`` 那一项的说明加上它（``init`` 写出的示例照它生成），部署的人在选的那一刻就看见代价。


## 加一个操作系统的设施，或补齐留口

在 ``<操作系统>/keeper.py`` 实现 ``Keeper``，在 ``<操作系统>/in_kernel.py`` 实现 ``InKernel``；与原文一样的几样直接引用原文（``macos/`` 就这样引
``linux/`` 的）。在选择处加一个分支，选出它的设施与它容得下的几种边界。类型检查照上面那一条排除它没有的。


## 改原文

原文是 ``linux/`` 与 ``systemd_scope/``。改了接口（四个 Protocol 里加一项、改一个签名），别的那几份没跟上时，按那个操作系统跑的类型检查当场
报出来：跑 ``just t tests/repository/test_platforms.py``，一份一份补齐。改了原文的做法而接口不变，先想一想同一件事在译本里是不是也该改。
``systemd_scope/keeper.py`` 自己答应的（认边界、请里面的停下、读数）由 ``tests/platforms/test_systemd_scope.py`` 守着；守护者怎样用它，另跑 ``just t tests/keeper/life tests/keeper/housekeeping``。


## 怎样验

.. code-block:: sh

   just t tests/platforms tests/repository/test_platforms.py tests/repository/test_organization.py   # 平台的测试、按平台的类型检查、包方向的合同
   pytest tests/platforms/macos                                                                       # 只在 macOS 上：照那里的 pytest.ini

没有 systemd 用户实例的 Linux 不用另找一台：把 ``XDG_RUNTIME_DIR`` 指到一个空目录、从环境里去掉 ``DBUS_SESSION_BUS_ADDRESS``，
``systemd-run --user`` 就当场失败，原话是 ``Failed to connect to bus: No such file or directory``，与豆包那台云沙箱的一样。测试里用
``tests/support/machines.py`` 的 ``without_systemd_user_instance`` 拿这样一份环境：``tests/platforms/test_process_tree_life.py`` 在里面以
``process_tree`` 起真的 ``serve``、杀掉它看守夜人收尾，``tests/cli/test_serving.py`` 在里面看 ``serve`` 拒绝开不起来的 scope。

macOS 那一份只在 CI 的 macOS 机器上真跑（:ref:`macOS 的译本`）；在这里改了它，按 Darwin 跑的类型检查守着它，
提交说明写明没在 macOS 上跑过。


## 坑在哪

* loommux#049：还没有人走过的环境，Docker 与 Kubernetes 默认的容器、系统容器、PID 命名空间、给进程树收紧一档的 subreaper。
  遇到其中一种，从那份记录接着做。
* loommux#029：Windows 的译本该怎样写，实测都在那里。
