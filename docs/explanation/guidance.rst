# 说明：一份正文，各扇门各自读

kernel-wait 交给用的人的话有三层：整套工具的摘要、每个操作的用法、每个选项的意思。读它们的有三扇门：IPython 里反射的人与
Agent、只有 Bash 的 Agent 与终端前的人、经 MCP 的 Agent。用法是同一份，差的只是各门自己的那几句。所以每层只写一份正文，
各门读它，只在末尾追加自己的。


## 约束

下面每一条都出自实测或源码，推出的形状由它们推出。

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 事实
     - 对设计的约束
   * - 经 MCP 的 Agent 读到的只有服务器交出的东西：工具的名字、描述、参数的 schema 与 server instructions（Claude Code 把
       instructions 放进开场的一段 system-reminder，“# MCP Server Instructions”）；项目的阅读文档要有人另外注入才到得了它眼前
     - 说明本身撑得起使用：用法写全，不指望读者另读一份文档
   * - 只有 Bash 的 Agent 读 ``kernel-wait --help`` 与 ``kernel-wait <命令> --help``；IPython 里读 ``kernel_wait.cell?``、
       ``help(kernel_wait)``
     - 三扇门要的是同一份用法，只差各门自己的那几句：句柄与参数、会话的默认、终端的 stdin 与退出码
   * - IPython 的读者会反射：``?``、``help()`` 读 docstring；经 MCP 与命令行的 Agent 交一段 Python 给 ``look`` 或 ``cell``，
       照样反射得到
     - 细节放在对象上，说明只做入口（loommux 的工具说明也这样：``loommux?``、``help(loommux)``，projects/loommux 的提交 941d81d）
   * - Claude Code 2.1.333 把 MCP 工具描述与 server instructions 默认截在前 4096 字，超出的不出声地丢掉，``/mcp`` 里照样显示全文；
       参数的说明不截；环境变量 ``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` 放开它（实测设 30000 时，2 万字的描述与 instructions
       原样进了请求）。workbench 的 ``.claude/settings.json5`` 设了 30000
     - 说明按用法该多长写多长；上限是宿主的设置，在宿主那里放开
   * - Claude Code 默认延迟加载 MCP 工具：开场只给模型工具名，ToolSearch 以后才读到描述；instructions 开场就在
     - 整套工具的摘要放进 instructions：模型开场就知道这组工具是做什么的
   * - 工作区的宿主把《关于Ipython工具的思考与践行》注入系统提示（``.claude/render-system-prompt.py``）
     - 说明不另带一份，照它的意思写
   * - 读者照着示例写；说出 IPython 本来的样子，读者会当成“这里不一样、要小心”（loommux 的提交 834a015、c4a813d）
     - 示例写推荐的写法，示例里的数有依据；只写与 IPython、与 Jupyter 不同的地方


## 推出的形状

### 从读的人站的地方写起

说明是写给用的人的：人在屏幕前看得见、摸得着的，在这里换成你经工具拿得到的样子（:ref:`服务于谁 <kernel-wait 的设计：为什么是这个形状::服务于谁>`）。
所以摘要从“人在 IPython 前怎样，你在这里怎样”写起，不从守护者怎样拉起 kernel、观察者怎样等写起；那些是维护者的事，在设计
文档里。管理员的事（看板、回收策略、在场）也不进说明：Agent 设默认、写 ``--kernel`` 的理由不靠它们也成立。

### 三层，每层一份正文

.. list-table::
   :header-rows: 1
   :widths: 14 26 20 20 20

   * - 层
     - 正文写在哪
     - IPython
     - 命令行
     - MCP
   * - 整套工具
     - ``kernel_wait`` 包的 docstring
     - ``kernel_wait?``
     - ``kernel-wait --help``
     - server instructions
   * - 每个操作
     - ``cell``、``look``、``wait`` 的 docstring
     - ``kernel_wait.cell?``
     - ``kernel-wait cell --help``
     - 工具描述
   * - 每个选项
     - ``contract/header.py`` 的选项表
     - ``%%kernel_wait?``
     - 帮助末尾的选项表
     - ``wait`` 工具的参数说明
   * - 对象
     - ``Watches``、``Outputs``、``Kernels`` 的 docstring；守护者那一侧是 ``Daemon``、``Kernel`` 与它们的命令
     - 反射
     - 交一段 Python 去反射
     - 交一段 Python 去反射

每层写什么，看读者什么时候读到它：

* 整套工具的摘要开场就在，一个会话读一次：这是什么、几样操作怎样配合、醒来那一页怎样读、细节去哪里反射。
* 每个操作的用法在动手的那一刻读：``cell`` 最长，格子头、两个闹钟怎样估、``--full-output``、``--kernel``、什么时候登记监视、
  什么时候开子 kernel；``look``、``wait`` 写自己的，闹钟同 ``cell``。
* 选项只说意思：是什么、默认多少。“别处已经指了名时只核对”这类只在某几扇门成立的话，挪进那几扇门的追加段。
* 对象写完整的用法地图：怎样登记、列出、取消监视，外部命令怎样放进监视；怎样开子 kernel、取句柄。说明指到这里为止。

### 各门只在末尾追加自己的

正文是 IPython 的样子，带着句柄与参数。各门在后面接一段自己的：

* MCP：先 ``use``；会话记得默认，工具不写 kernel 时都交给它；往别的 kernel 交一格写 ``--kernel``，只管这一格。
* 命令行：“当前是终端”：每次调用是一个新进程，``NAME`` 必写；源码走 stdin 或 ``--source``；退出码；地址从
  ``KERNEL_WAIT_URL`` 来；图在这里是占位符；正文里 Python 的参数在这里用不上。
* IPython：原生的环境，不追加。

正文里有、这扇门用不上的，追加段说一句，读者知道自己在哪个环境，不必把正文剪成几份。

### 投影在哪里做

* 命令行：开发时由 ``scripts/export_terminal.py`` 把正文写进 ``help.json``，看帮助不导入观察者、不连服务
  （:ref:`命令行：每一样公共能力一条命令`）；顶层取包的 docstring 整段。手写命令取同名函数说明的摘要与解释：``:param``、
  ``:returns``、``:raises`` 说的是 Python 的参数、返回与异常，终端有 NAME、选项与退出码；切法是 Hypermorph 的
  ``hypermorph.explain``，与对象命令的终端帮助同一份，原文原样。终端的追加段在 ``cli.py``，接在后面。
* MCP：门建工具表时取包与函数的 docstring，接上 MCP 的追加段；instructions 也是这样来的，不另写一份。
* 测试核对每扇门交出的说明以同一份正文开头。


## 边界

* 宿主不放开描述的上限时（没设 ``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` 的 Claude Code），超过 4096 字的说明不出声地被截掉：
  ``cell`` 的工具描述与 instructions 都比它长。workbench 放开了；在别处用，照样在宿主那里放开。
* 不读 instructions 的宿主，模型只从各工具的描述起步，摘要里的地图它看不到。


## 考虑过、因何不取

**照 loommux 的做法，在 MCP 门里手写工具说明与 instructions。**三扇门各写一份就互不知道：命令行顶层只剩一句标语，MCP 的
``wait`` 参数说明讲着句柄、路由与命令行的 ``NAME``，那是 MCP 的模型身边没有的东西；改一处，另两处不跟。

**每扇门写一份合身的说明。**用法是同一份，差的只是各门那几句；三份正文迟早说法不一，读者在三处读到三种说法。

**说明里带上一份《关于Ipython工具的思考与践行》。**宿主已经注入，再带就是两份。说明照它的意思写。

**设一道门禁，挡住超过 4096 字的说明。**4096 是宿主的默认值，可以放开；为它把说明砍短，是借了宿主默认值的约束（一隅·经七）。

**说明从项目的标语“格子只启动，等待在别处”起笔。**那是监视的机制（:doc:`watches`），读的人要知道的是怎样像人坐在 IPython
前那样用它；机制在摘要里只是其中一行。

**说明里讲在场与按住。**那是给管理员的（:doc:`recycling`）；loommux 也用测试挡住工具说明里资源管理的词（提交 7de3ca5）。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 说明只做入口，细节在对象上
     - loommux 的工具说明（提交 941d81d）
     - ``loommux?``、``help(loommux)``：一个类比代替一串解释，用法的权威在对象上
   * - 两个闹钟讲成总超时与 read timeout，示例里的数有依据
     - loommux 的工具说明（提交 9ea2713、834a015）
     - 用读者已有的结构讲；示例写推荐的写法，按这次在跑的东西估整数秒
   * - 只写不同于默认的
     - 布拉格学派的标记理论（loommux 的提交 c4a813d）
     - 说出无标记的默认，就成了“这里不一样”的信号
   * - 一份正文，按读者投影
     - docparts 按读者拼阅读文档；Hypermorph 从对象描述投影命令行与 MCP
     - 写一次，读的地方各取各的
