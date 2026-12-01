# kernel-wait

这份文件是源码的投影，不是一份要同步维护的文档：每一行都从 ``src/`` 与
``tests/`` 下的源码读出，重跑 ``docparts map`` 即可重算；与源码不一致时
检查会失败，所以它不会比源码旧。

每个文件一段。首行是 ``文件名`` 与规模，下面是四个字段：

* ``:F:`` 它负责什么，取自模块 docstring 的首段第一行；
* ``:A:`` 它导出哪些名字，取自 ``__all__``；
* ``:R:`` 依赖的两头：``→`` 是它依赖谁，``←`` 是谁依赖它；都按 import 语句
  算，只算仓库内部；
* ``:S:`` 是读代码读不出来、又错不得的约束；括号里是它在源码中的行号。

规模写在方括号里：[T] 不足 100 行、[S] 100 到 200、[M] 200 到 400、[L] 更多。
同一目录内按被依赖次数从多到少排——排得越前，动它牵得越广。
``:S: -`` 与 ``:A: -`` 表示这一项确实为空，不是漏填。

拿到一个不熟的仓库：先扫文件名与 ``:F:``，找到你要说的那个词落在哪个
文件；再看目标文件的 ``:R: ←``，那是动手时要连带检查的清单；动手之前
看 ``:S:``，那是不能改错的地方。设计理由与跨模块的推导在
``docs/explanation/``，不在这份文件里。

## src/kernel_wait

``kernel_wait/`` [S]
   :F: kernel-wait：格子只启动，等待在别处。
   :A: AwayUndeclaredError, Daemon, Kernel, McpDoor, NameTakenError, NoParentError, NotAKernelError, OperatedSinceError, Presence, SlashInNameError, TimelessPolicyError, Wakeup, cell, cell_finished, cell_part, cell_settled, create_app, daemon, glance_finished, glance_part, is_idle, look, notify, speaker, wait, watch_finished, watch_part
   :R: → application.py, http.py, kernel.py, mcp.py, presence.py, selection.py, sideband.py, waiting.py
   :R: ← keepers.py, test_cell_watches.py, test_door.py, test_environment.py, test_groups.py, test_history_command.py, test_history_outputs.py, test_interrupt.py, test_kernels.py, test_life_history.py, test_lifeline.py, test_look.py, test_mcp.py, test_notices.py, test_outputs.py, test_readings.py, test_reaping.py, test_supervision.py, test_watches.py, test_workbench.py
   :S: ``-``

``kernel.py`` [L]
   :F: kernel 对象：一个 kernel 的此刻，以及几个立即返回的按钮。
   :A: wall_clock, OperatedSinceError, Cell, Watch, Entry, Kernel
   :R: → delivery.py, header.py, events.py
   :R: ← kernel_wait/, application.py, board.py, presence.py, recycling.py, selection.py, test_board.py, test_history_command.py, test_kernel.py, test_presence.py, test_recycling.py, test_supervision.py, test_waiting.py
   :S: ``-``

``events.py`` [T]
   :F: 读者交给 kernel 对象的事件。kernel 对象只处理这些事件，不接触 Jupyter 协议（翻译在 :mod:`kernel_wait.reader`）。
   :A: CellRunning, CellOutput, CellFinished, WatchStarted, WatchOutput, WatchFinished, Notice
   :R: → ``-``
   :R: ← application.py, history.py, kernel.py, reader.py, test_board.py, test_history_command.py, test_kernel.py, test_reader.py, test_recycling.py, test_waiting.py
   :S: ``-``

``names.py`` [T]
   :F: 守护者、kernel 与命令行共用的几个名字：两个环境变量与三个固定的对象身份。
   :A: NAME_VARIABLE, URL_VARIABLE, DAEMON_ID, BOARD_ID, PRESENCE_ID
   :R: → ``-``
   :R: ← application.py, attendance.py, cli.py, kernels.py, mcp.py, process.py, test_cli.py, test_mcp.py, test_presence.py, test_recycling.py
   :S: ``-``

``application.py`` [L]
   :F: 守护者：托管它的应用 :func:`daemon`、``daemon`` 对象、每个 kernel 的监督与看板的读数；自动回收、在场簿在别的模块。
   :A: BOARD_SECONDS, NameTakenError, SlashInNameError, NoParentError, TimelessPolicyError, Daemon
   :R: → board.py, events.py, kernel.py, names.py, presence.py, process.py, reader.py, recycling.py, selection.py, mcp.py
   :R: ← kernel_wait/, kernels.py, serving.py, keepers.py, test_board.py, test_groups.py, test_presence.py, test_reaping.py, test_recycling.py
   :S: ``-``

``selection.py`` [M]
   :F: 筛选：哪些 kernel 合一个条件。人在页面上挑、回收器照策略收，问的都是这一处。
   :A: Running, Group, Filter, AwayUndeclaredError, Pick, Sight, Household, family, household, group_of, sights_of, check, matching, due, until_next
   :R: → kernel.py
   :R: ← kernel_wait/, application.py, board.py, recycling.py, serving.py, test_recycling.py, test_selection.py
   :S: ``-``

``delivery.py`` [S]
   :F: 交付：一格的输出交到读的人眼前的那一下，看得见的字在 8,192 个 token 以内就整段给，超了换成一段提示语。
   :A: ENCODING, LIMIT, visible, tokens, deliver, omitted_cell, omitted_glance, omitted_watch
   :R: → ``-``
   :R: ← history.py, kernel.py, sideband.py, waiting.py, test_delivery.py, test_kernel.py
   :S: ``-``

``header.py`` [M]
   :F: 格子头：一格第一行的 ``%%kernel_wait``，说这一格的约定与等它的说法。
   :A: MAGIC, HeaderError, Header, parse, same_kernel, options_help, option_help, read, dissolve, HELP, load_ipython_extension
   :R: → ``-``
   :R: ← cli.py, kernel.py, mcp.py, waiting.py, test_cli.py, test_header.py
   :S: ``-``

``presence.py`` [S]
   :F: 在场簿：使用者对守护者说“我还在，别收”的地方（``docs/explanation/design.rst`` 的“在场：有人一直踩，就别收”）。
   :A: Seen, Arrived, Left, NotAKernelError, Presence
   :R: → kernel.py
   :R: ← kernel_wait/, application.py, attendance.py, board.py, test_presence.py, test_recycling.py
   :S: ``-``

``waiting.py`` [L]
   :F: 观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。
   :A: DEFAULT_SECONDS, Wakeup, format_duration, is_idle, cell_finished, cell_settled, glance_finished, watch_finished, cell_part, watch_part, glance_part
   :R: → delivery.py, header.py
   :R: ← kernel_wait/, http.py, mcp.py, test_cli.py, test_door.py, test_waiting.py
   :S: ``-``

``mcp.py`` [L]
   :F: MCP 门：宿主只会说 MCP 的 Agent 管自己手上的 kernel，会话记得默认（``docs/explanation/design.rst`` 的“MCP 那扇门”）。
   :A: McpDoor
   :R: → header.py, waiting.py, attendance.py, http.py, names.py
   :R: ← kernel_wait/, application.py, http.py, serving.py
   :S: ``-``

``sideband.py`` [M]
   :F: 旁路消息：监视对守护者说的控制话（``docs/reference/spec.rst`` 的"旁路消息"），以及环境的话（workbench 的 notice 约定）。
   :A: MIME, NOTICE_MIME, FRAMES, NoticeFields, Registered, Done, send, notify, speaker, here, load_ipython_extension, payload_in, notice_in, notice_fields
   :R: → delivery.py
   :R: ← kernel_wait/, reader.py, watches.py, test_reader.py
   :S: ``-``

``attendance.py`` [T]
   :F: 按住：一位参与者一直在场的那一段，向在场簿成对投“来了一位”“走了一位”。
   :A: ``-``
   :R: → names.py, presence.py
   :R: ← http.py, mcp.py, test_presence.py
   :S: ``-``

``board.py`` [M]
   :F: 看板：各 kernel 此刻在干什么、占多少资源，一行一个，像 ``top``（``docs/reference/spec.rst`` 的"对象 board"）。
   :A: Usage, Summary, Row, Machine, Round, Board, summary_of
   :R: → kernel.py, presence.py, selection.py
   :R: ← application.py, test_board.py, test_recycling.py
   :S: ``-``

``http.py`` [M]
   :F: 门：一个地址上的对象协议、检查器、kernel-wait 的页面，三条交回醒来那一页的路由，与一条按住的路由。
   :A: BROWSER, NoKernelError, CellRequest, LookRequest, WaitRequest, create_app
   :R: → waiting.py, attendance.py, mcp.py
   :R: ← kernel_wait/, mcp.py, serving.py
   :S: ``-``

``process.py`` [M]
   :F: 一个 kernel 进程：启动、执行、看一眼、重启、停下并收掉这一生、等它退出。
   :A: READY_SECONDS, SETTLE_SECONDS, SCOPE, KernelProcess
   :R: → names.py
   :R: ← application.py, test_lifeline.py, test_reaping.py
   :S: ``-``

``reader.py`` [S]
   :F: 读者：读一个 kernel 的 iopub 与 shell 两个通道，把 Jupyter 消息译成 kernel 对象认得的事件。
   :A: Translator
   :R: → sideband.py, events.py
   :R: ← application.py, history.py, test_reader.py
   :S: ``-``

``cli.py`` [M]
   :F: 命令行 ``kernel-wait``：一位信使，每次调用一个请求。
   :A: URL, parser, main
   :R: → header.py, names.py, serving.py
   :R: ← __main__.py, test_cli.py
   :S: ``-``

``recycling.py`` [T]
   :F: 自动回收：守护者里的一位客户端，照存下来的筛选（``daemon`` 的 ``recycle_when``，每组至多一条）用 ``recycle(seen=)`` 收。
   :A: ``-``
   :R: → kernel.py, selection.py
   :R: ← application.py, test_recycling.py
   :S: ``-``

``serving.py`` [S]
   :F: ``kernel-wait serve``：守护进程的入口。
   :A: address, reachable, serve, parser, main
   :R: → application.py, http.py, mcp.py, selection.py
   :R: ← cli.py, test_cli.py
   :S: ``-``

``kernels.py`` [S]
   :F: kernel 里：``Kernels`` 连回守护者，管别的 kernel。
   :A: Kernels, load_ipython_extension
   :R: → names.py, application.py
   :R: ← test_kernels.py
   :S: ``-``

``underscore.py`` [T]
   :F: kernel 里：不进历史的执行（看一眼）不改 ``_``，作为 IPython 扩展加载（``--ext kernel_wait.underscore``）。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← test_underscore.py
   :S: ``-``

``__main__.py`` [T]
   :F: ``python -m kernel_wait`` 运行命令行，与 ``kernel-wait`` 是同一组命令。
   :A: ``-``
   :R: → cli.py
   :R: ← ``-``
   :S: ``-``

``history.py`` [M]
   :F: kernel 里：把每一格的完整输出写进这一生的历史库，``Outputs`` 读它。
   :A: READ_SECONDS, Outputs, load_ipython_extension
   :R: → delivery.py, events.py, reader.py
   :R: ← ``-``
   :S: ``-``

``lifeline.py`` [S]
   :F: kernel 里：守护者不在了，这一生自己收掉。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``wakeup.py`` [T]
   :F: kernel 里：让 SIGINT 叫醒事件循环，作为 IPython 扩展加载（``--ext kernel_wait.wakeup``）。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``watches.py`` [S]
   :F: kernel 里的监视登记处，作为 IPython 扩展加载（``--ext kernel_wait.watches``）。
   :A: Watch, Watches, load_ipython_extension
   :R: → sideband.py
   :R: ← ``-``
   :S: ``-``

## tests

``conftest.py`` [T]
   :F: 全部测试共用的配置：守卫、后端与托管守护者的夹具。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_board.py`` [M]
   :F: 看板：投影怎样成行，读数怎样按第几次拉起落到行上，一生的 cgroup 怎样读成读数（docs/reference/spec.rst 的"对象 board"）。
   :A: ``-``
   :R: → application.py, board.py, events.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_cell_watches.py`` [T]
   :F: cell 等这一格登记的监视、格子头（docs/explanation/design.rst 的“格子头：提交与等待写在一起”）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_cli.py`` [L]
   :F: 命令行（docs/reference/spec.rst 的“命令行”）：一位信使，每次调用一个请求。
   :A: ``-``
   :R: → cli.py, header.py, serving.py, waiting.py, names.py
   :R: ← ``-``
   :S: ``-``

``test_delivery.py`` [T]
   :F: 交付规则：看得见的字、o200k 的 token 数与上界、提示语（docs/reference/spec.rst 的“醒来那一页”）。
   :A: ``-``
   :R: → delivery.py
   :R: ← ``-``
   :S: ``-``

``test_door.py`` [M]
   :F: 门（docs/reference/spec.rst 的“门”）：三条路由替隔着网络的读者等，交回醒来那一页。
   :A: ``-``
   :R: → kernel_wait/, waiting.py
   :R: ← ``-``
   :S: ``-``

``test_entry.py`` [T]
   :F: 守护进程的入口：``serve --port 0 --announce`` 由系统挑端口，开始听以后报一行实际地址（spec.rst 的“托管”）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_environment.py`` [T]
   :F: 守护者拉起每一生时交给它的名字与地址（docs/explanation/design.rst 的“kernel 里的 Kernels”）。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_groups.py`` [T]
   :F: 一组 kernel（docs/explanation/design.rst 的“一组 kernel：名字就是组，回收带走子树”）：名字就是组，回收带走子树。
   :A: ``-``
   :R: → kernel_wait/, application.py
   :R: ← ``-``
   :S: ``-``

``test_header.py`` [S]
   :F: 格子头：语法、kernel 里的转换（docs/reference/spec.rst 的“格子头”）。
   :A: ``-``
   :R: → header.py
   :R: ← ``-``
   :S: ``-``

``test_history_command.py`` [S]
   :F: kernel 对象的只读命令 ``history``：翻这一生的历史（docs/reference/spec.rst 的“历史”）。
   :A: ``-``
   :R: → kernel_wait/, events.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_history_outputs.py`` [S]
   :F: kernel 里的记录器（``kernel_wait.history``）：每一格的完整输出写进这一生的历史库。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_interrupt.py`` [T]
   :F: 中断只打前台（docs/explanation/design.rst 的“中断只打前台”）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_kernel.py`` [L]
   :F: kernel 对象：守卫的原话、状态的流转、槽位的覆盖、旧一生的结论（docs/reference/spec.rst 的"kernel 对象"）。
   :A: ``-``
   :R: → delivery.py, kernel.py, events.py
   :R: ← ``-``
   :S: ``-``

``test_kernels.py`` [S]
   :F: kernel 里的 Kernels（docs/explanation/design.rst 的“kernel 里的 Kernels”）：连回守护者，管别的 kernel。
   :A: ``-``
   :R: → kernel_wait/, kernels.py
   :R: ← ``-``
   :S: ``-``

``test_life_history.py`` [S]
   :F: 每一生一个历史库（docs/explanation/design.rst 的“这一生的历史”）：kernel 的输入写进这一生自己的库，这一生结束时删掉。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_lifeline.py`` [S]
   :F: 守护者不在了，这一生自己收掉：守夜人等守护者退出，删掉这一生的目录，写 ``cgroup.kill``。
   :A: ``-``
   :R: → kernel_wait/, process.py
   :R: ← ``-``
   :S: ``-``

``test_look.py`` [T]
   :F: 看一眼（docs/explanation/design.rst 的“看一眼”）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_mcp.py`` [S]
   :F: MCP 门（docs/explanation/design.rst 的“MCP 那扇门”）：会话记得默认，流开着就替会话按住默认的那一台。
   :A: ``-``
   :R: → kernel_wait/, names.py
   :R: ← ``-``
   :S: ``-``

``test_notices.py`` [T]
   :F: 环境的话从哪里来（docs/explanation/design.rst 的“环境的话：信封、上界与来源”）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_outputs.py`` [T]
   :F: ``Outputs``：kernel 里读这一生每一格的输出。起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_package.py`` [T]
   :F: 包的公开名字：导入子模块不改变它们指的东西。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_presence.py`` [T]
   :F: 在场簿（docs/explanation/design.rst 的“在场”）：结束了的那一生的声明随之删去，同名再开的新一生不继承旧的。
   :A: ``-``
   :R: → application.py, attendance.py, kernel.py, names.py, presence.py
   :R: ← ``-``
   :S: ``-``

``test_reader.py`` [S]
   :F: 读者的翻译：拿消息字典直接喂 Translator，核对译出的事件（docs/reference/spec.rst 的"读者的翻译"）。
   :A: ``-``
   :R: → sideband.py, events.py, reader.py
   :R: ← ``-``
   :S: ``-``

``test_readings.py`` [T]
   :F: 看板的读数：这一生的 cgroup 的工作集。起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_reaping.py`` [S]
   :F: 一生一个 cgroup：kernel 派生的进程，逃出进程组的也在这一生结束时收掉。
   :A: ``-``
   :R: → kernel_wait/, application.py, process.py
   :R: ← ``-``
   :S: ``-``

``test_recycling.py`` [M]
   :F: 自动回收：回收器怎样照看板与存下来的筛选收，看板的 select 怎样挑（docs/explanation/design.rst 的“最后操作与回收”）。
   :A: ``-``
   :R: → application.py, board.py, events.py, kernel.py, names.py, presence.py, recycling.py, selection.py
   :R: ← ``-``
   :S: ``-``

``test_selection.py`` [S]
   :F: 筛选（docs/explanation/design.rst 的“最后操作与回收”与“在场”）：哪些行合一个条件，下一行什么时候合上。用固定时间测。
   :A: ``-``
   :R: → selection.py
   :R: ← ``-``
   :S: ``-``

``test_story.py`` [T]
   :F: 旅程进门禁：子进程跑 story/journey.py（与 just story 同一个入口），每一幕带断言，非零退出就把它说的交出来。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_supervision.py`` [T]
   :F: 监督看已经提交的状态（docs/explanation/design.rst 的“监督看已经提交的状态”）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_underscore.py`` [T]
   :F: kernel 里：不进历史的执行不改 ``_``（docs/explanation/design.rst 的“看一眼”）。用一个只有命名空间与事件的 shell 替身。
   :A: ``-``
   :R: → underscore.py
   :R: ← ``-``
   :S: ``-``

``test_waiting.py`` [L]
   :F: 等待的四种醒法：在本地 Runtime 里打开一个小对象，用真实的观察会话核对 wait（docs/reference/spec.rst 的"观察者的等"）。
   :A: ``-``
   :R: → waiting.py, events.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_watches.py`` [T]
   :F: kernel 里的监视（docs/reference/spec.rst 的“kernel 里”）：出错、取消、返回值与同名再登记。起真实的守护者与 kernel。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

``test_workbench.py`` [T]
   :F: 在 IPython 里托管守护者：Hypermorph 的 Workbench 进入 ``kernel_wait.daemon``（docs/how-to/host.rst）。
   :A: ``-``
   :R: → kernel_wait/
   :R: ← ``-``
   :S: ``-``

## tests/support

``doors.py`` [T]
   :F: 把一个 ASGI 应用挂在本机端口上。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``gates.py`` [T]
   :F: 闸门：kernel 里的一格等测试打开的一扇门，“什么时候放它走”由测试决定，不靠它睡多久。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``keepers.py`` [T]
   :F: 在测试进程里托管守护者：Runtime、守护者与本地客户端，以及领一台空闲的 kernel。
   :A: ``-``
   :R: → kernel_wait/, application.py
   :R: ← ``-``
   :S: ``-``

``procfs.py`` [T]
   :F: 从 /proc、cgroup 与 systemd 用户实例看测试起的进程与 scope：回收、守夜人这些测试要看的外部状态。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## tests/support/kernel_coverage

``sitecustomize.py`` [T]
   :F: 测试起的 kernel 趁活着把覆盖数据写下：守护者停 kernel 时它最后收到的是 SIGKILL，退出时来不及写。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``
