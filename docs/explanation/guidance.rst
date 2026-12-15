# 说明：一份正文，各扇门各自读

loommux 交给用的人的话有三层：整套工具的摘要、每个操作的用法、每个选项的意思。读它们的有三扇门：IPython 里反射的人与
Agent、只有 Bash 的 Agent 与终端前的人、经 MCP 的 Agent。用法是同一份，差的只是各门自己的那几句。所以每层只写一份正文，
各门读它，只在末尾追加自己的。三扇门不是三个并列的环境：从哪扇门进来，交进去的格子都在同一台 IPython 里。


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
   * - 只有 Bash 的 Agent 读 ``loommux --help`` 与 ``loommux <命令> --help``；IPython 里读 ``loommux.cell?``、
       ``help(loommux)``
     - 三扇门要的是同一份用法，只差各门自己的那几句：句柄与参数、会话的默认、终端的 stdin 与退出码
   * - IPython 的读者会反射：``?``、``help()`` 读 docstring；经 MCP 与命令行的 Agent 交一段 Python 给 ``look`` 或 ``cell``，
       照样反射得到
     - 细节放在对象上，说明只做入口（loommux 0.4 的工具说明也这样：``loommux?``、``help(loommux)``，提交 941d81d）
   * - 每扇门交进去的格子都在 loommux 的 kernel 里跑，kernel 里有 ``loommux`` 的 Python 接口与 ``Kernels``：
       ``tests/in_kernel/test_kernels.py`` 的 ``test_a_kernel_creates_a_sibling_and_runs_a_cell_in_it`` 交进 kernel 的那一格里写着
       ``Kernels.create``、``loommux.wait(b, loommux.is_idle)``、``loommux.cell(b, ...)``。终端与 MCP 的命令是从外面
       进门的路
     - 正文里 Python 的写法（句柄、``until``、``on``，``:param``、``:returns``、``:raises``）对每扇门都用得上：读的人在格子里
       操控 kernel 时写的就是它。正文整段交给每扇门，不切字段；终端与 MCP 的追加段点明“进了格子就是 IPython”
   * - ``cell``、``look``、``wait`` 都对一台 kernel 操作，各门指名的办法三条相同：IPython 是第一个参数的句柄；命令行是位置参数
       ``KERNEL``，格子头的 ``--kernel`` 只核对；MCP 是参数 ``kernel``，``cell``、``look`` 写在格子头的 ``--kernel`` 也认，不写时是会话的默认
     - ``--kernel`` 的说明写三条共有的意思：哪一台 kernel。怎样指名、不写时是谁，写在各门自己的话里
   * - 命令行要 ``KERNEL`` 写在格子头的选项前面（``cli.py`` 的 ``main`` 拒收写在号前面的选项：argparse 会把选项的值当成号）；
       argparse 自己写的 usage 把位置参数排在选项后面
     - usage 行由命令行照格子头的选项表写，``KERNEL`` 在前：读的人动手前最先读到的那一行就教对写法
   * - Claude Code 2.1.333 把 MCP 工具描述与 server instructions 默认截在前 4096 字，超出的不出声地丢掉，``/mcp`` 里照样显示全文；
       参数的说明不截；环境变量 ``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` 放开它（实测设 30000 时，2 万字的描述与 instructions
       原样进了请求）。workbench 的 ``.claude/settings.json5`` 设了 30000
     - 说明按用法该多长写多长；上限是宿主的设置，在宿主那里放开
   * - Claude Code 默认延迟加载 MCP 工具：开场只给模型工具名，ToolSearch 以后才读到描述；instructions 开场就在
     - 整套工具的摘要放进 instructions：模型开场就知道这组工具是做什么的
   * - 工作区的宿主把《关于Ipython工具的思考与践行》注入系统提示（``.claude/render-system-prompt.py``）
     - 说明不另带一份，照它的意思写
   * - 读者照着示例写；说出 IPython 本来的样子，读者会当成“这里不一样、要小心”（loommux 0.4 的提交 834a015、c4a813d）
     - 示例写推荐的写法，示例里的数有依据；只写与 IPython、与 Jupyter 不同的地方
   * - 只有一个例子时，例子的样子会被读成写法的边界。heredoc 的说明起初只举 ``shellwork.run(<<BASH, cwd=here)``：小亮见到几位读者以为只有
       shellwork 能用；2026-12-14 请全新的 Claude Code 会话（Haiku 5.5）把一段日志当一个值来统计，4 个里有 1 个先写 ``def keep(s): return s``，
       再写 ``log = keep(<<'LOG')``，以为它只能放在函数的括号里
     - 一种通用的写法，先说它是什么，例子换几种位置、几个接收的一方；读者认得的同类直接点名（Ruby 的 heredoc），再只写与它不同的地方
   * - 教一件“不做也看不出错”的事，先讲道理还是先讲动作，差得很远。2026-12-14 给全新的 Claude Code 会话（Haiku 5.5）读 ``docs/how-to/letters.rst``
       的一节，再请它等一个文件出现、别占着等：先说“你停下以后没有谁会替你留意，只答应一声他就白等了”、再给动作的，5 个里 5 个挂了条件、
       自己醒来；先给动作、把不这样做会怎样放到例子后面的，5 个里 0 个
     - 这样的事，先写不做会怎样，动作紧跟着；写完拿新会话考一遍
   * - 一条消息里的几个工具调用，读的人要等它们全部回来才读得到其中任何一页；Claude Code 还一个接一个地执行它们。守护者的日志里，
       一格 264.551 秒的 ``cell-71`` 结束 18 毫秒以后，同一条消息里的 ``look-3`` 才开始，执行了 14 毫秒；会话记录里同一条消息的两个 ``cell``，
       第一格在闹钟内跑完的 299 次，第二格全都照常执行。2026-12-07 到 14 日的 Claude Code 会话里，同一条消息既交 ``cell`` 又交 ``look`` 的
       100 次，在 26 个会话里，主会话、分身与 subagent 都有；20 次那一格跑了 5 秒以上，最长 264.5 秒。一眼里多半是与那一格无关的阅读
       （``read``、``rg``、``git status``），不少还给一眼写了自己的格子头：读的人把看一眼当成了与长格子并行的第二条车道。``look`` 与摘要
       原来从“主壳正被一格占着……前台忙着也进得去”说起，说了一眼什么时候进得去，没说读的人什么时候才交得出它。这样交不报错，
       一眼照常看完，读的人看不出自己白等了
     - 看一眼是拿回控制权以后的事。摘要、``cell``、``look`` 三处都先写同一条消息里交的后果，再写动作：查进度，闹钟写短、回来再看；
       跑着还要做别的事，长活登记成监视。不靠给工具标只读来修：宿主即使并发执行，整批也是全部回来才交给读的人
   * - 读的人是这间工作区里的 Agent（:ref:`服务于谁 <loommux 的设计：为什么是这个形状::服务于谁>`）；每台 kernel 开机就由
       ``.loommux/startup/20-shellwork.ipy`` 导入 shellwork 并装上它的扩展，``shellwork.run`` 开机就能用
     - 说明直接点名工作区的工具，例子照它们的写法；教程指到它们自己的那一份（shellwork 是 ``projects/shellwork/IPYTHON.md``），
       不在这里另写一份


## 推出的形状

### 从读的人站的地方写起

说明是写给用的人的：人在屏幕前看得见、摸得着的，在这里换成你经工具拿得到的样子（:ref:`服务于谁 <loommux 的设计：为什么是这个形状::服务于谁>`）。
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
     - ``loommux`` 包的 docstring
     - ``loommux?``
     - ``loommux --help``
     - server instructions
   * - 每个操作
     - ``cell``、``look``、``wait`` 的 docstring
     - ``loommux.cell?``
     - ``loommux cell --help``
     - 工具描述
   * - 每个选项
     - ``contract/header.py`` 的选项表
     - ``%%loommux?``
     - 帮助末尾的选项表
     - ``cell``、``look``、``wait`` 的参数说明
   * - 对象
     - ``Watches``、``Outputs``、``Kernels`` 的 docstring；守护者那一侧是 ``Daemon``、``Kernel`` 与它们的命令
     - 反射
     - 交一段 Python 去反射
     - 交一段 Python 去反射

每层写什么，看读者什么时候读到它：

* 整套工具的摘要开场就在，一个会话读一次：这是什么、几样操作怎样配合、醒来那一页怎样读、细节去哪里反射。
* 每个操作的用法在动手的那一刻读：``cell`` 最长，格子头、两个闹钟怎样估、``--full-output``、``--kernel``、什么时候登记监视、
  什么时候开子 kernel；``look``、``wait`` 写自己的，闹钟同 ``cell``。
* 选项只说意思：是什么、默认多少。``--kernel`` 说的是“哪一台 kernel”，``cell``、``look``、``wait`` 三条都通。“别处已经指了名时
  只核对”“不写时是会话的默认”这类只在某几扇门成立的话，挪进那几扇门的追加段或参数说明。
* 对象写完整的用法地图：怎样登记、列出、取消监视，外部命令怎样放进监视；怎样开子 kernel、取句柄。说明指到这里为止。

### 进了格子就是 IPython

终端与 MCP 的命令是从外面进门的路：交一格、看一眼、接着等，交进去的源码在 loommux 的 kernel 里跑，那里是一台完整的
IPython，``loommux`` 的 Python 接口与 ``Kernels`` 都在手边。读的人进了门，要在格子里开子 kernel、按条件等、往别的 kernel
交一格，写的就是正文里 Python 的那一套。所以正文对每扇门都是用得上的话：句柄、``until``、``on`` 与 ``:raises``，在 IPython
里是调用的写法，在终端与 MCP 里是格子里的写法。

读的人自己不一定想得到这一层。loommux#015 的读者实测里，只读终端帮助的读者把 ``watches.start``、``Kernels.create`` 读成
“要进 kernel 里才有意义”的话，顶层的 ``Outputs``、``watches`` 读成噪声，可她交的格子本来就在 kernel 里。缺的是一座桥：说明
要点出“进了格子就是 IPython”。桥写在终端与 MCP 的追加段里，IPython 的读者本来就站在桥的那一头。

桥架上以后照同一个情景再测（2026-12-02，另一位只读 ``--help`` 的读者，情景外加一步：在 demo 里开子 kernel，让 demo 的变量拿到
子 kernel 算出的结果）：她读到“进了格子就是 IPython”就决定把 Python 送进格子，六步都做完，说没有哪段帮助“不是给 Bash 读者的”。
剩下的摩擦在字段与例子上：``Wakeup`` 怎样取出字（她靠 ``dir()`` 反射才找到 ``output``），``loommux.cell`` 怎样调用（从
``:param`` 拼出来）。所以三个操作的 ``:returns:`` 指出 ``output`` 与 ``reason``，``cell`` 开子 kernel 的例子补一行在格子里直接交给它
的写法：字段与正文本来就交给每扇门，补在那里，三扇门一起得到。

### 各门只在末尾追加自己的

正文整段交给每扇门，各门在后面接一段自己的：这扇门的命令与正文怎样对应，进了格子就是 IPython。

* MCP：先 ``use``；会话记得默认，工具不写 kernel 时都交给它；往别的 kernel 交一格写 ``kernel``，只管这一格；正文讲的格子头选项各是哪个参数。
  格子里正文的 Python 写法照样用，句柄由 ``Kernels.get``、``Kernels.create`` 交回。
* 命令行：“当前是终端”：每次调用是一个新进程，``KERNEL`` 必写；源码走 stdin 或 ``--source``；退出码；地址从
  ``LOOMMUX_URL`` 来；图在这里是占位符；``daemon create`` 按下就返回，接着 ``wait`` 等它启动好（:ref:`命令行：每一样公共能力一条命令`
  早就这样定，帮助里原来没写）；交进去的格子里，正文的 Python 写法照样用。
* IPython：原生的环境，不追加。

这扇门真有不同的地方才写进追加段：图在终端是一行占位符；终端的 ``daemon create`` 按下就返回，MCP 的 ``use`` 等 kernel 启动好
才交回，所以“申请以后先等”只有终端要说。读者知道自己在哪个环境，不必把正文剪成几份。

### 投影在哪里做

* 命令行：开发时由 ``scripts/export_terminal.py`` 把正文写进 ``help.json``，看帮助不导入观察者、不连服务
  （:ref:`命令行：每一样公共能力一条命令`）；顶层取包的 docstring 整段，``cell``、``look``、``wait`` 取同名函数的 docstring 整段，
  字段在内。终端的追加段在 ``cli.py``，接在后面；usage 行照格子头的选项表写，``KERNEL`` 在前，选项的说明照旧印在帮助末尾。
  对象命令（``daemon create``、``kernel KERNEL history``……）的帮助是 Hypermorph 的 ``terminal_help``，切走 ``:param``：那些参数
  一一投成了命令行的选项，说明就印在选项旁边，字段换了地方，没有丢。
* MCP：门建工具表时取包与函数的 docstring 整段，接上 MCP 的追加段；instructions 也是这样来的，不另写一份。``cell``、``look``、
  ``wait`` 的参数取格子头选项的说明，``kernel`` 后面接 MCP 自己的半句（不写时是会话的默认）。
* 测试核对每扇门交出的说明以同一份正文开头。


## 边界

* 宿主不放开描述的上限时（没设 ``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` 的 Claude Code），超过 4096 字的说明不出声地被截掉：
  ``cell`` 的工具描述与 instructions 都比它长。workbench 放开了；在别处用，照样在宿主那里放开。
* 不读 instructions 的宿主，模型只从各工具的描述起步，摘要里的地图它看不到。


## 考虑过、因何不取

**照 loommux 0.4 的做法，在 MCP 门里手写工具说明与 instructions。**三扇门各写一份就互不知道：命令行顶层只剩一句标语，MCP 的
``wait`` 参数说明讲着句柄、路由与命令行的 ``KERNEL``，那是 MCP 的模型身边没有的东西；改一处，另两处不跟。

**每扇门写一份合身的说明。**用法是同一份，差的只是各门那几句；三份正文迟早说法不一，读者在三处读到三种说法。

**终端与 MCP 切掉字段，只交摘要与解释。**loommux 的提交 ec6d3ed 为终端这样做过（照 Hypermorph 的“说明有结构”），理由是
``:param``、``:returns``、``:raises`` 说的是 Python 的参数、返回与异常，终端有 KERNEL、选项与退出码；修 loommux#015 时一度
也想让 MCP 跟着切。它的前提是三扇门三个环境，可进了格子就是 IPython（:ref:`进了格子就是 IPython`）：切掉的正是读的人在格子
里操控 kernel 时要写的东西。读者实测的摩擦也不在字段上，在没有人点破这一层。对象命令切字段是另一回事：它的参数一一投成了
选项。

**把格子头选项注册进 argparse，让 usage 与 options 栏自己列出它们。**argparse 写的 usage 把位置参数排在选项后面，教的顺序
与“KERNEL 写在选项前面”相反；选项还要解析两遍，argparse 一遍、格子头的解析器一遍，两份规矩迟早不一。usage 行照选项表写，
说明照旧只在格子头那一处。

**“当前是终端”挪到正文前面。**loommux#015 的读者说要读到末尾才知道怎么敲。读的模型读完整页再动手，动手前最先读到的是
usage 行；把 usage 行写全，怎么敲在第一行就有了。挪到前面要另立“这扇门的话放在哪”的规矩，换不来别的。

**把 ``--kernel`` 当成 ``cell`` 专有的选项。**它原来的说明是“这一格交给哪个 kernel”，站在 ``cell`` 的位置写，印在 ``look``、
``wait`` 的帮助里，读起来像这两条不该有它。可一眼也是交一段源码，``wait`` 等的也是一台 kernel 上的格子与监视：三条都对一台
kernel 操作，意思相同，写一份，说三条共有的那一层。

**``wait`` 里讲 ``until`` 的那一段挪进 ``:param until:``，好让切字段的门读不到。**正文整段交给每扇门以后没有门切字段，
那一段在格子里用得上，留在解释里。

**说明里带上一份《关于Ipython工具的思考与践行》。**宿主已经注入，再带就是两份。说明照它的意思写。

**设一道门禁，挡住超过 4096 字的说明。**4096 是宿主的默认值，可以放开；为它把说明砍短，是借了宿主默认值的约束（一隅·经七）。

**说明从项目的标语“格子只启动，等待在别处”起笔。**那是监视的机制（:doc:`watches`），读的人要知道的是怎样像人坐在 IPython
前那样用它；机制在摘要里只是其中一行。

**说明里讲在场与按住。**那是给管理员的（:doc:`recycling`）；loommux 0.4 也用测试挡住工具说明里资源管理的词（提交 7de3ca5）。

**说明只讲机制，不点名 shellwork，免得 PyPI 上的读者查不到。**2026-12-12 写中断的说明时差点这样定。这是借来的约束：用 loommux 的
就是这间工作区里的 Agent，PyPI 只用来换电脑时取代码。只讲“交给一个按进程组管的库”，读的人知道该有这样一件工具，却不知道手边
就有一件、该怎么写。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 说明只做入口，细节在对象上
     - loommux 0.4 的工具说明（提交 941d81d）
     - loommux 0.4 的 ``loommux?``、``help(loommux)``：一个类比代替一串解释，用法的权威在对象上
   * - 两个闹钟讲成总超时与 read timeout，示例里的数有依据
     - loommux 0.4 的工具说明（提交 9ea2713、834a015）
     - 用读者已有的结构讲；示例写推荐的写法，按这次在跑的东西估整数秒
   * - 只写不同于默认的
     - 布拉格学派的标记理论（loommux 0.4 的提交 c4a813d）
     - 说出无标记的默认，就成了“这里不一样”的信号
   * - 一份正文，按读者投影
     - docparts 按读者拼阅读文档；Hypermorph 从对象描述投影命令行与 MCP
     - 写一次，读的地方各取各的
