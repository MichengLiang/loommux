# 配置：往上找最近的 .loommux/

托管守护进程的人要说几件事：听在哪里，每一生以什么为界，开机给每个 kernel 装什么环境，没人用的 kernel 什么时候收，日志存在哪里、留几天。
这些写在一个目录里，像 git 的仓库：在哪里起守护进程，就从那里往上找最近的 ``.loommux/``；命令行在这棵树里敲，找到的是
同一个，也就知道守护者听在哪里。


## 约束

下面每一条都出自实测、源码或已经走过的路，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - 工具从启动的目录往上找自己的配置，最近的那个算：git 找 ``.git``，just 找 ``justfile``，Ruff 与 pytest 找 ``pyproject.toml``，
       Claude Code 找 ``CLAUDE.md`` 与 ``.claude/``；IPython 的 profile 目录里是 ``ipython_config.py`` 与 ``startup/``。loommux 0.4 照这些
       定过 ``.loommux/``（它的 ``docs/kernel-environment-design.md`` 第 4、5 节），workbench 根上的 ``.loommux/`` 里已经有
       ``config.py`` 与 ``startup/``（体征、agy 的环境）
     - 一个目录装配置与开机文件，从启动的目录往上找最近的，也可以点名
   * - 守护进程由它的主人在自己的目录树里起，配置与 kernel 里跑的代码是同一个人写的；just 执行目录里的 ``justfile``、pytest 执行
       ``conftest.py`` 也是这样（loommux 0.4 第 4.1 节）
     - 配置文件可以是一段 Python
   * - 一个值能在两处设，读其中一处的人就不知道它是多少（loommux 0.4 第 4.3 节）。这里有一位具体的读者：命令行要知道守护者
       听在哪里
     - 每项设置只有一个入口：配置文件；``serve`` 的选项不另设一份
   * - 命令行的入口只导入标准库，每次调用一个新进程（:ref:`命令行：每一样公共能力一条命令`）
     - 找目录、读配置只用标准库，放 ``contract``
   * - 在 kernel 里起的命令行，环境里有守护者交给那一生的地址；有名字没有地址时不退回默认地址，实测退回时落在另一个守护者的
       kernel 上（:ref:`命令行：每一样公共能力一条命令`）
     - 环境里的地址比配置准；在守护者没交出地址的 kernel 里，配置里的地址同样不退回
   * - 守护者自己不存状态，日志是往外流的记录，存不存、存到哪里由宿主定（:ref:`各归其位`、:ref:`日志：发生过什么，写给看守的人与复盘的人`）；记录已有 JSON 一行的写法。
       kernel 里的记录经管道汇给守护者，只有守护者一个进程写出口（:ref:`两种进程，汇成一条流`）
     - 日志的文件出口由配置给；单个写者，标准库按时间滚动的处理器够用
   * - 小亮隔一个周期复盘 Agent 怎样用（2026-12-02）；``~/.claude`` 这类用户目录被清空过，留得住的是 workbench（工作区的记忆）
     - 默认存在配置目录里，按天成文件，留一段日子
   * - 页面上“设为自动回收”存下的是每组一条筛选（``keeper/housekeeping/selection.py`` 的 ``Filter``）
     - 配置里的回收策略就是这个形状，不另造一种写法
   * - 同是 Linux，有的机器交出 systemd 用户实例，有的没有（多数容器与云沙箱）；这台机器是哪一种，起守护进程的人最清楚
       （小亮，2026-12-17；:ref:`平台：两个方向，各有原文与译本`）
     - 每一生以什么为界写在配置里，守护者不探测；它在绑端口之前核对写下的（或默认的）那一种开不开得起来


## 推出的形状

### 找到它

``serve`` 从它的工作目录往上，第一个是目录的 ``.loommux`` 就是它；``serve --config DIR`` 点名一个，不再找。一个都没有时，每项
设置取默认，没有开机文件，日志只写终端。守护者启动时写一条 ``daemon.config``：用的哪个目录，是找到的、点名的还是没有，就像
``git rev-parse --show-toplevel`` 回答“我在哪个仓库里”。

最近的那个算，所以一棵树里可以有几层：workbench 根上的那一份给每天用的守护者，一个项目自己放一份，在项目里起的找到它自己的
（loommux 自己的 ``.loommux/`` 就是开发用的那一份，听 8812；每天用的那一台在 workbench 根上，听默认的 8811），像嵌套的 git 仓库。

目录里只读两样，别的东西（笔记、开机文件要读的数据）放着不碍事：

.. code-block:: text

   .loommux/
       config.py      设置；守护者启动时执行一次
       startup/       开机文件：.py 与 .ipy，按名字的顺序，每个 kernel 开机与重启时执行
       logs/          日志的默认去处（.gitignore 里）
       .gitignore     logs/ 与 __pycache__/

``config.py`` 与 ``startup/`` 里有哪些文件，在守护者启动时读一次：改了配置、加或删开机文件，重启守护者才生效。``daemon`` 对象上的
解释器、开机文件因此是常量事实（:ref:`kernel 对象只放此刻`）。开机文件的内容不在这时读：交给每一生的是路径，IPython 在那一生开机
时读它，所以改一个已有的开机文件，重启那个 kernel 就生效（2026-12-03 实测：改了内容，重启以后的那一生执行的是新的；新加的
文件，重启 kernel 不执行）。

### config.py：普通名字就是设置

``config.py`` 是一个 Python 模块（Sphinx 的 ``conf.py``、IPython 的 ``ipython_config.py`` 是同一种）。它可以导入、可以算，比如
由 ``__file__`` 算一个路径；以 ``_`` 开头的名字、导入的模块、定义的类与函数都是它自己的，不读。其余每个模块级的名字都必须
是下表的一项：写错一个名字就不启动，而不是带着默认值跑上一天。值的类型或取值不对，同样不启动。

.. list-table::
   :header-rows: 1
   :widths: 18 22 60

   * - 名字
     - 默认
     - 意思
   * - ``host``
     - ``"127.0.0.1"``
     - 守护者听在哪个地址；IPv6 也可以，例如 ``"::1"``
   * - ``port``
     - ``8811``
     - 端口；``0`` 由系统挑一个空着的（托管它的程序配 ``--announce`` 读实际的那一个）
   * - ``boundary``
     - ``None``
     - 每一生以什么为界：``None`` 取这个操作系统的原文，Linux 上是 ``"systemd_scope"``（systemd 用户实例的一个 scope，一个 cgroup）；
       没有 systemd 用户实例的 Linux 写 ``"process_tree"``（进程组加以 kernel 为根的进程树，守得住的弱一档）。这台机器上没有这一种、
       或开不起来，``serve`` 不启动（:ref:`用哪一种边界：部署的人说，serve 核对`）
   * - ``recycle_when``
     - ``{}``
     - 自动回收：组名到一条筛选，形状与页面上存下的相同；组名 ``"declared"``（有人声明过在场）、``"undeclared"``（没声明过），
       键 ``idle_minutes``、``away_minutes``（只给 ``"declared"``）、``running``（``"exclude"``、``"include"``、``"only"``），
       两个时间至少写一个，都写时都到了才收。默认什么都不收；运行中在页面上改，只活到守护者重启，不写回这里
   * - ``log_level``
     - ``"info"``
     - 终端上从哪一级起印
   * - ``log_dir``
     - ``"logs"``
     - 日志文件的目录，相对路径按 ``.loommux/`` 解析；``None`` 不落盘
   * - ``log_keep_days``
     - ``30``
     - 日志过零点换一个文件；今天这一份之外再留几份旧的（``backupCount``）

每一项的名字、默认、意思只声明一处（``contract`` 里），启动时的校验、``init`` 写出的示例、这张表的来源都是它。

``serve`` 只剩两个选项：``--config DIR`` 说用哪个目录，``--announce`` 是托管它的程序要的那一行地址（:ref:`守护者是一个宿主持有的应用`）。
测试与旅程要别的值（``port = 0``、一个开机文件），各写一个临时的 ``.loommux/`` 再点名。

托管在 IPython 里的守护者（``loommux.daemon``）不读配置：宿主是那段 Python，值由它交给 ``daemon`` 的参数。配置是 ``serve``
这位宿主取值的地方。

### startup/：开机文件

``startup/`` 里名字以 ``.py``、``.ipy`` 结尾的文件，按名字的顺序，每个 kernel 开机与重启时执行，与 IPython profile 的
``startup/`` 同一个约定；别的文件不管。它取代 ``serve --startup FILE``。

### 日志落盘

日志的文件出口照 :ref:`日志：发生过什么，写给看守的人与复盘的人` 已定的记录写：JSON 一行一条，复盘直接按行读。文件是 ``<log_dir>/daemon.jsonl``，过零点滚成
``daemon.jsonl.2026-12-02``，留 ``log_keep_days`` 天（标准库的 ``TimedRotatingFileHandler``，``when="midnight"``）。只有守护者
一个进程写它，按时间滚动的处理器在多个写者下不安全的那一条碰不到。

文件固定从 INFO 记起：复盘要的里程碑与每一次请求的结局都在这一层；DEBUG 是排查时打开、在终端上看的。终端的级别由
``log_level`` 定，根 logger 取两者里低的那一个，kernel 里的级别随根（:ref:`日志：发生过什么，写给看守的人与复盘的人`），所以终端调成 ``warning`` 时文件里照样有
INFO。文件名不带产品的名字：它在 ``.loommux/`` 里，已经说了是谁的。

### init：生成一个带注释的目录

``loommux.init(directory=".")`` 与 ``loommux init [DIR]`` 在那里建 ``.loommux/``：``config.py`` 里每一项设置都在，
注释掉，上面一行是它的意思，写的是默认值；``startup/`` 是空的；``.gitignore`` 写 ``logs/`` 与 ``__pycache__/``。已经在的文件一个
不覆盖，交回哪些是新建的、哪些原来就在。示例由设置的声明生成，与校验同一处，所以不会与代码对不上（Jupyter 的
``--generate-config`` 也是这样：每个选项注释着，上面是它的说明，取自 traitlets 的声明）。

### 谁读它

守护者读全部；命令行读它的地址。这是 git 的另一半：在这棵树里敲哪一条命令，都找得到这个“仓库”。命令行连哪里，依次是：

1. ``--url``；
2. 环境里的 ``LOOMMUX_URL``：在 kernel 里，它是托管这一生的守护者，最准；
3. 在一个 kernel 里、而它的守护者没交出地址（有名字、没有地址）：不往下退，没写 ``--url`` 就报错；
4. 最近的 ``.loommux/`` 里的 ``host``、``port``（通配地址换成回环，与 ``serve`` 交给 kernel 的相同）；
5. ``http://127.0.0.1:8811``。

命令行读到的配置写错了，同样报错，说的与 ``serve`` 拒绝启动时的同一句：地址不知道是多少，连哪里都是猜。


## 边界

* 配置与开机文件有哪些，在守护者启动时读一次；改了要重启守护者。开机文件的内容每一生开机时现读。页面上改的回收策略只活到守护者重启。
* 命令行每次调用执行一遍 ``config.py``：里面导入了重的东西，每条命令都付那一份。
* 文件按天滚，一天里的量没有上界；量由事件目录定（轮询、心跳不记，:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
* 写 fd 2 的东西（ipykernel 自己的应用日志、kernel 里子进程的 stderr）不在这一条流里，文件里也没有（:ref:`日志：发生过什么，写给看守的人与复盘的人` 的边界）。
* kernel 照常读 IPython 自己的 profile（``IPYTHONDIR``，通常是 ``~/.ipython/profile_default``：``ipython_config.py``、
  ``ipython_kernel_config.py``、``startup/``）与 ``PYTHONSTARTUP``；只有历史库是每一生自己的（:ref:`这一生的历史`）。工作区的
  约定是那里不放东西：开机给 kernel 装的环境只写在 ``.loommux/startup/``。


## 考虑过、因何不取

**TOML（``config.toml``）。**不用执行代码，可这个目录里已经是 ``config.py``，IPython 也是这个约定；Python 写得出由 ``__file__``
算出的路径（:ref:`约束 <配置：往上找最近的 .loommux/::约束>`）。

**只看启动的目录，不往上找；或者只认 ``--config``。**在项目里起的找不到工作区的那一份；只认点名，是拿主人的树防主人自己
（loommux 0.4 第 4.1 节走过这条路，又改回往上找）。

**kernel 用私有的 IPython 与 Jupyter 配置目录，不读用户的 profile 与 ``PYTHONSTARTUP``。**loommux 0.4 这样做过：拉起 kernel 时
换掉 ``IPYTHONDIR``、``JUPYTER_CONFIG_DIR``，关掉 ``exec_PYTHONSTARTUP``。profile 是起守护者的同一个人在自己用户目录里的配置，
隔开它，与上一条一样是拿主人的东西防主人自己；而换掉的环境变量会传给 kernel 里起的 ``ipython``、``jupyter``，它们随之换了
配置，是替调用者做了一个看不见的决定。工作区不往 profile 里放东西，它就不是第二个入口（:ref:`边界 <配置：往上找最近的 .loommux/::边界>`）。

**``serve`` 的选项留着，盖过配置。**一个值两个入口：``serve --port 9000`` 起的守护者，这棵树里的命令行照配置连 8811。

**环境变量作第二层。**同上；loommux 0.4 删掉了它的八个 ``LOOMMUX_*`` 设置变量（第 4.3 节）。``LOOMMUX_URL`` 不是设置，是守护者
告诉一生“我在哪里”，留着。

**页面上改的回收策略写回 ``config.py``。**配置是人写的代码，机器往里写会冲掉注释与手写的计算。

**每个 kernel 开机时重读 ``startup/``。**加一个文件不用重启守护者，可 ``daemon`` 对象上的开机文件就不再是常量，读它的人看到的
与下一生执行的可能不同；目录里的东西统一在启动时读一次。

**日志按大小滚动，或存到 ``~/.local/state``。**复盘按周期翻，按天成文件，翻哪天就是哪个文件；用户目录被清空过，配置目录
在工作区里，跟着工作区走。

**写错的配置，命令行忽略它、退回默认地址。**退回的 8811 上可能是另一个守护者，命令落在别人的 kernel 上，与“在 kernel 里不退回”
同一个缘故。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 往上找最近的 ``.loommux/``，可以点名
     - git 的 ``.git``、just、Ruff 与 pytest 的配置发现；loommux 0.4 的 ``kernel-environment-design.md``
     - 最近的算；启动时说清用的是哪一个
   * - ``config.py`` 与 ``startup/``，普通名字是设置，写错不启动
     - IPython 的 profile 目录、Sphinx 的 ``conf.py``；argparse 与 Ruff 拒绝不认识的选项
     - 一个目录装设置与开机文件；不认识的名字是错，不是默认
   * - ``init`` 写出注释掉的每一项
     - Jupyter 的 ``--generate-config``、``git init``
     - 示例由声明生成；不覆盖已有的
   * - 配置目录里放自己的 ``.gitignore``
     - pytest 与 Ruff 的缓存目录
     - 生成的东西不进版本库，不劳使用者记得
   * - 日志按天滚动
     - 标准库 ``logging.handlers.TimedRotatingFileHandler``
     - 过零点换文件，留几份
