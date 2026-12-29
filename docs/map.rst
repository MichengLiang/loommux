# loommux 的地图

这份文件是源码的投影，不是一份要同步维护的文档：每一行都从 ``src/`` 与
``tests/`` 下的源码读出，``docparts check`` 开跑时先重拼它。要改哪一行，
改它的源码；手改这里，下一次重拼就盖掉。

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

## src/loommux

``loommux/`` [T]
   :F: loommux：IPython 的 Agent 前端。
   :A: ``-``
   :R: → ``-``
   :R: ← tools.py, launch.py, test_cli.py, test_serving.py, test_history_page.py, test_mcp.py, test_routes.py, test_heredoc.py, test_kernels.py, test_outputs.py, test_watches.py, test_expectation.py, in_kernel/test_history.py, test_interrupt.py, test_life_history.py, in_kernel/test_logs.py, test_look.py, in_kernel/test_notices.py, test_pager.py, test_reply.py, test_verbatim.py, test_readings.py, kernel_object/test_history.py, test_sleeps.py, test_code.py, test_environment.py, test_isolation.py, test_process.py, test_supervision.py, test_groups.py, test_hosting.py, keeper/test_logs.py, test_cell_watches.py, observer/test_logs.py, test_omitted.py, test_relay.py, test_lifeline.py, test_process_tree_life.py, test_organization.py, test_asleep.py, cells.py, keepers.py
   :S: ``-``

``serving.py`` [M]
   :F: ``loommux serve``：守护进程的入口。
   :A: configure_logging, serve, parser, main
   :R: → config.py, contract/logs.py, app.py, door.py, application.py, daemon_object.py, selection.py, platforms/keeper.py
   :R: ← cli.py, test_cli.py, test_serving.py
   :S: ``-``

``cli.py`` [M]
   :F: 命令行 ``loommux``：一位信使，每次调用一个请求。
   :A: parser, main
   :R: → config.py, contract/header.py, names.py, serving.py
   :R: ← __main__.py, test_cli.py
   :S: ``-``

``__main__.py`` [T]
   :F: ``python -m loommux`` 运行命令行，与 ``loommux`` 是同一组命令。
   :A: ``-``
   :R: → cli.py
   :R: ← ``-``
   :S: ``-``

## src/loommux/contract

``contract/logs.py`` [M]
   :F: 日志的约定：一条记录的形状、事件目录与两种写法（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
   :A: KERNEL, LAUNCH, DOOR, DOORS, LAUNCH_STAGES, Event, OUTCOMES, REASONS, CATALOG, event, moment, Context, TerminalFormatter, JsonFormatter, record_from_json
   :R: → ``-``
   :R: ← app.py, attendance.py, sessions.py, tools.py, history.py, lifeline.py, in_kernel/logs.py, watches.py, reply.py, application.py, daemon_object.py, readings.py, recycling.py, kernel.py, process.py, reader.py, supervision.py, page.py, relay.py, waiting.py, serving.py, contract/test_logs.py, test_sleeps.py, test_supervision.py, keeper/test_logs.py, test_relay.py, test_asleep.py, logbook.py
   :S: ``-``

``names.py`` [T]
   :F: 守护者、kernel 与命令行共用的几个名字：五个环境变量、三个固定的对象身份，kernel 的号与一格的坐标的写法。
   :A: KERNEL_VARIABLE, URL_VARIABLE, LOG_FD_VARIABLE, LOG_LEVEL_VARIABLE, BOUNDARY_VARIABLE, DAEMON_ID, BOARD_ID, PRESENCE_ID, kernel_id_problem, child_of, output_label, input_label, output_coordinate, input_coordinate, parent_of, root_of, within
   :R: → ``-``
   :R: ← cli.py, contract/header.py, attendance.py, lookup.py, tools.py, lifeline.py, in_kernel/logs.py, kernels.py, application.py, daemon_object.py, selection.py, kernel.py, notices.py, process.py, supervision.py, page.py, relay.py, test_cli.py, test_names.py, test_attendance.py, test_mcp.py, test_presence.py, test_recycling.py, test_relay.py, test_lifeline.py
   :S: ``-``

``events.py`` [S]
   :F: 读者交给 kernel 对象的事件：kernel 对象只处理这些事件，不接触 Jupyter 协议。
   :A: CellRunning, CellOutput, CellFinished, CellMoved, WatchStarted, WatchOutput, WatchMoved, WatchFinished, WatchReminded, WatchCancelling, Notice, WorkingDirectory
   :R: → segments.py
   :R: ← translator.py, history.py, kernel.py, notices.py, reader.py, supervision.py, test_translator.py, test_board.py, test_recycling.py, test_commands.py, kernel_object/test_history.py, test_letters.py, test_lives.py, kernel_object/test_notices.py, test_sleeps.py, test_slots.py, test_watch_slots.py, keeper/test_logs.py, test_asleep.py, test_called.py, test_delivered.py, test_recalled.py, seams/test_waiting.py, puppets.py
   :S: ``-``

``refusals.py`` [T]
   :F: 守护者各对象的公开拒绝。任何一端的客户端按类型接住它们，不为此导入守护者。
   :A: refusal, refused, NoParentError, NoDirectoryError, TimelessPolicyError, AwayUndeclaredError, KeeperLeavingError, KeeperOutdatedError, BrokenCodeError, NotAKernelError, LetterTooLongError, OperatedSinceError
   :R: → ``-``
   :R: ← kernels.py, application.py, daemon_object.py, board.py, presence.py, recycling.py, selection.py, kernel.py, code.py, process.py, waiting.py, test_refusals.py, test_recycling.py, test_selection.py, test_commands.py, test_letters.py, test_code.py, test_groups.py
   :S: ``-``

``segments.py`` [S]
   :F: 一格的输出是什么、怎样取：一串分段，字与图按先后排着（:ref:`存：一串分段`、:ref:`取：各扇门各取所需`）。
   :A: BITMAPS, Display, Picture, has_bitmap, append, joined, picture, placeholder, terminal, blocks, pictures
   :R: → ``-``
   :R: ← events.py, translator.py, history.py, outputs.py, watches.py, kernel.py, state.py, conditions.py, page.py, waiting.py, test_segments.py, test_translator.py, test_history_page.py, test_slots.py, test_conditions.py, test_pictures.py
   :S: ``-``

``delivery.py`` [S]
   :F: 交付：一格的输出交到读的人眼前的那一下，看得见的字在 8,192 个 token 以内就整段给，超了换成一段提示语。
   :A: ENCODING, LIMIT, visible, tokens, deliver, omitted_cell, omitted_glance, omitted_watch
   :R: → ``-``
   :R: ← outputs.py, watches.py, in_kernel/sideband.py, notices.py, page.py, test_delivery.py, in_kernel/test_logs.py, test_letters.py, kernel_object/test_notices.py, test_lamps.py, test_page.py
   :S: ``-``

``contract/header.py`` [M]
   :F: 格子头：一格第一行的 ``%%loommux``，说这一格的约定与等它的说法。
   :A: MAGIC, PREFIX, HeaderError, KernelMismatchError, Header, kernel_id, arguments_of, parse, same_kernel, options_help, usage, option_help, parse_text, read, head, HELP
   :R: → names.py
   :R: ← cli.py, tools.py, in_kernel/header.py, heredoc.py, kernel.py, waiting.py, test_cli.py, test_estimates.py, contract/test_header.py, observer/test_logs.py
   :S: ``-``

``contract/sideband.py`` [S]
   :F: 旁路消息与环境的话在消息里的样子：kernel 里发、读者读，两边照这一份。
   :A: MIME, NOTICE_MIME, ACTIVITY_MIME, EXPECTATION_KEY, Expectation, NoticeFields, Registered, Done, Remind, Cancelling, payload_in, notice_in, notice_fields
   :R: → ``-``
   :R: ← translator.py, in_kernel/sideband.py, kernel.py, state.py, process.py, supervision.py, relay.py, test_translator.py, test_isolation.py, test_relay.py
   :S: ``-``

``clocks.py`` [T]
   :F: 两只钟：几点用墙上的，多久用睡着时会停的（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。
   :A: ASLEEP_FROM, Reading, read, asleep_between, worked
   :R: → ``-``
   :R: ← kernel.py, sleeps.py, page.py, waiting.py, test_clocks.py, test_sleeps.py, test_asleep.py, clockwork.py
   :S: ``-``

``estimates.py`` [T]
   :F: 交格子、等一件事的人对这件工作的两个预估：预计多久做完、健康时最长安静多久（:ref:`预估写成对工作的断言`）。
   :A: DEFAULT_SECONDS, DONE_WITHIN, LONGEST_QUIET, NO_TIMEOUT, Said, Estimates
   :R: → ``-``
   :R: ← app.py, kernel.py, waiting.py, test_estimates.py, observer/test_waiting.py
   :S: ``-``

``config.py`` [M]
   :F: 起守护进程的人在哪里说话：往上找最近的 ``.loommux/``（:ref:`配置：往上找最近的 .loommux/`）。
   :A: DIRECTORY, LEVELS, ConfigError, Settings, SETTINGS, address, reachable, URL, find, locate, load, startup_files, log_file, render, init
   :R: → ``-``
   :R: ← cli.py, serving.py, test_cli.py, test_config.py
   :S: ``-``

``translator.py`` [S]
   :F: 把 Jupyter 消息译成事件：守护者的读者与 kernel 里的记录器用同一份翻译，两边的输出因此是同一份。
   :A: Translator
   :R: → segments.py, contract/sideband.py, events.py
   :R: ← history.py, reader.py, supervision.py, test_translator.py
   :S: ``-``

``callbacks.py`` [T]
   :F: 照 IPython 的样子报一个事件回调的错：kernel 里接管了 ``events.trigger`` 的几个扩展照它说话。
   :A: report
   :R: → ``-``
   :R: ← figures.py, interrupt.py
   :S: ``-``

``contract/`` [T]
   :F: 约定：几处照同一份说话的东西，每一样只写在这里一处（:ref:`代码住在哪里：按进程分包，合同守着方向::推出的形状`）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/door

``attendance.py`` [T]
   :F: 按住：一位参与者一直在场的那一段，向在场簿成对投“来了一位”“走了一位”。
   :A: ``-``
   :R: → contract/logs.py, names.py, presence.py
   :R: ← app.py, sessions.py, test_attendance.py, keeper/test_logs.py
   :S: ``-``

``app.py`` [M]
   :F: 门：一个地址上的对象协议、检查器、loommux 的页面，三条交回醒来那一页的路由，一条交回历史里那一页的，与一条按住的路由。
   :A: BROWSER, CellRequest, LookRequest, WaitRequest, create_app
   :R: → contract/logs.py, estimates.py, attendance.py, leaving.py, lookup.py, waiting.py, page.py, door.py
   :R: ← serving.py, test_routes.py
   :S: ``-``

``leaving.py`` [T]
   :F: 读的人走了，替他等的那次等待随之取消：HTTP 的路由与 MCP 的工具用的是同一处。
   :A: ``-``
   :R: → page.py
   :R: ← app.py, tools.py
   :S: ``-``

``lookup.py`` [T]
   :F: 按号取一个 kernel 的句柄：HTTP 的路由与 MCP 的工具问的是同一处。
   :A: NoKernelError
   :R: → names.py
   :R: ← app.py, tools.py
   :S: ``-``

``door/`` [T]
   :F: 门：守护者进程对外的一个地址，替隔着网络的读者做观察者的事（交回那一页的路由、按住、MCP）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/door/mcp

``sessions.py`` [M]
   :F: 会话：每个 MCP 会话的默认与它此刻开着的流；流开着又有默认，就替它按住那一台。
   :A: SESSION_HEADER, Sessions, ObserveSessions
   :R: → contract/logs.py, attendance.py, hosts.py
   :R: ← door.py, tools.py, test_attendance.py, test_mcp.py
   :S: ``-``

``door.py`` [T]
   :F: MCP 门：宿主只会说 MCP 的 Agent 管自己手上的 kernel，会话记得默认（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）。
   :A: McpDoor
   :R: → sessions.py, tools.py
   :R: ← app.py, serving.py
   :S: ``-``

``tools.py`` [L]
   :F: MCP 的工具表：只投管自己 kernel 的几样；``cell``、``look``、``wait`` 调观察者的同一组函数，交回同一页。
   :A: KERNEL_META, server
   :R: → loommux/, contract/header.py, contract/logs.py, names.py, leaving.py, lookup.py, sessions.py, kernel.py, waiting.py, conditions.py, page.py
   :R: ← door.py, test_mcp.py
   :S: ``-``

``mcp/`` [T]
   :F: MCP 门：``McpDoor`` 装配两半——会话（默认与流上的在场）与工具表。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/in_kernel

``in_kernel/sideband.py`` [S]
   :F: kernel 里说话：监视对守护者说的控制话，以及环境的话。
   :A: FRAMES, send, notify, Say, speaker, here, load_ipython_extension
   :R: → delivery.py, contract/sideband.py
   :R: ← history.py, heredoc.py, watches.py
   :S: ``-``

``in_kernel/header.py`` [T]
   :F: kernel 里：化掉格子头，并在写错时说出怎样写（语法在 :mod:`loommux.contract.header`）。
   :A: dissolve, load_ipython_extension
   :R: → contract/header.py
   :R: ← test_heredoc.py, in_kernel/test_header.py
   :S: ``-``

``history.py`` [M]
   :F: kernel 里：把每一格的完整输出写进这一生的历史库，再交出一个只读的入口。
   :A: READ_SECONDS, Reader, reader, load_ipython_extension
   :R: → contract/logs.py, segments.py, events.py, translator.py, in_kernel/sideband.py, platforms/in_kernel.py
   :R: ← outputs.py, test_outputs.py
   :S: ``-``

``interrupt.py`` [T]
   :F: kernel 里：中断落在开头的钩子里也结束这一格，作为 IPython 扩展加载（``--ext loommux.in_kernel.interrupt``）。
   :A: BEFORE_BODY, load_ipython_extension
   :R: → callbacks.py
   :R: ← reply.py, test_reply.py
   :S: ``-``

``launch.py`` [T]
   :F: kernel 的入口：守护者按路径运行它，拉起每一生；``loommux`` 从此出自这个文件所在的那一份。
   :A: EXTENSIONS, main
   :R: → loommux/
   :R: ← test_organization.py
   :S: ``-``

``lifeline.py`` [T]
   :F: kernel 里：守护者不在了，这一生自己收掉，作为 IPython 扩展加载（``--ext loommux.in_kernel.lifeline``）。
   :A: before_leaving, load_ipython_extension
   :R: → contract/logs.py, names.py, platforms/in_kernel.py
   :R: ← watches.py
   :S: 收后代也只有一个管的人。ipykernel 7.4 答应 shutdown_request 以后，先给自己进程组里的后代反复发 SIGTERM，等到一个不剩才退出；被杀掉却没人收尸的（kernel 里一个普通的 Popen）一直算在内，一轮信号要等 14 秒，``atexit`` 轮不到，道别的期限先到了。(90)
   :S: ipykernel 7.4 一答应 shutdown_request 就设 exit_now，0.1 秒以后停下主循环，不等别的：监视的 finally、收到打断还要收拾一会儿的异步格子，超过这 0.1 秒就被截断。(93)

``in_kernel/logs.py`` [S]
   :F: kernel 里：loommux 自己的记录写成 JSON 一行，经守护者给的专用管道汇进守护者那一条流。
   :A: OWN, load_ipython_extension
   :R: → contract/logs.py, names.py, platforms/in_kernel.py
   :R: ← in_kernel/test_logs.py
   :S: ``-``

``reply.py`` [S]
   :F: kernel 里：每个执行请求都有回执，作为 IPython 扩展加载（``--ext loommux.in_kernel.reply``）。
   :A: AFTER_BODY, load_ipython_extension
   :R: → contract/logs.py, interrupt.py
   :R: ← test_reply.py
   :S: 补发时现取 session.send，不用加载时的那一个：history 扩展晚于本扩展加载，在 session.send 外又包一层，(99)

``underscore.py`` [T]
   :F: kernel 里：不进历史的执行（看一眼）只显示值，不记下它，作为 IPython 扩展加载（``--ext loommux.in_kernel.underscore``）。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← test_underscore.py
   :S: ``-``

``in_kernel/`` [T]
   :F: kernel 里：入口 launch.py、它以 --ext 装进每个 kernel 的 IPython 扩展，以及守夜人。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``environment.py`` [T]
   :F: kernel 里：子进程的环境不替程序上色，分页写明，作为 IPython 扩展加载（``--ext loommux.in_kernel.environment``）。
   :A: load_ipython_extension
   :R: → platforms/in_kernel.py
   :R: ← ``-``
   :S: ``-``

``figures.py`` [T]
   :F: kernel 里：前台画的图不归看一眼，作为 IPython 扩展加载（``--ext loommux.in_kernel.figures``）。
   :A: load_ipython_extension
   :R: → callbacks.py
   :R: ← ``-``
   :S: ``-``

``pager.py`` [T]
   :F: kernel 里：``obj?``、``obj??`` 的说明直接打印出来，作为 IPython 扩展加载（``--ext loommux.in_kernel.pager``）。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``quiet.py`` [T]
   :F: kernel 里：看一眼的值显示与否只看它自己的分号，作为 IPython 扩展加载（``--ext loommux.in_kernel.quiet``）。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``verbatim.py`` [T]
   :F: kernel 里：交来的源码原样执行，不剥会话提示符，作为 IPython 扩展加载（``--ext loommux.in_kernel.verbatim``）。
   :A: load_ipython_extension
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``wakeup.py`` [T]
   :F: kernel 里：让 SIGINT 叫醒事件循环，作为 IPython 扩展加载（``--ext loommux.in_kernel.wakeup``）。
   :A: load_ipython_extension
   :R: → platforms/in_kernel.py
   :R: ← ``-``
   :S: ``-``

## src/loommux/in_kernel/prelude

``heredoc.py`` [M]
   :F: kernel 里：heredoc，``f(<<PATCH, cwd=here)`` 把下面一段文字原样当作一个 ``str``，作为 IPython 扩展加载。
   :A: Bodies, Transform, Fill, load_ipython_extension
   :R: → contract/header.py, in_kernel/sideband.py
   :R: ← test_heredoc.py
   :S: ``-``

``kernels.py`` [M]
   :F: kernel 里：``Kernels`` 连回守护者，管别的 kernel。
   :A: Kernels, load_ipython_extension
   :R: → names.py, refusals.py
   :R: ← test_kernels.py
   :S: ``-``

``outputs.py`` [S]
   :F: kernel 里生来就有的 ``Out``：读这一生每一格的输出。
   :A: Shown, Outputs, load_ipython_extension
   :R: → delivery.py, segments.py, history.py
   :R: ← test_outputs.py
   :S: ``-``

``watches.py`` [L]
   :F: kernel 里的监视登记处，作为 IPython 扩展加载（``--ext loommux.in_kernel.prelude.watches``）。
   :A: Watch, Watches, load_ipython_extension
   :R: → delivery.py, contract/logs.py, segments.py, lifeline.py, in_kernel/sideband.py
   :R: ← test_watches.py
   :S: 取消请求在协程返回之前发出，就以 cancelled 结束、不显示它交回的值：它等的事恰好已经完成时，取消推迟到下一次回调，协程先走完、不再经过 await（loommux#048）。(324)

``prelude/`` [T]
   :F: kernel 里生来就有的能力：不用导入、开机就在的写法与名字，一样一个模块，各是一个 IPython 扩展。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/keeper

``daemon_object.py`` [M]
   :F: ``daemon`` 对象：申请 kernel、发号的地方，与自动回收存下的策略。
   :A: checked_policy, Daemon
   :R: → contract/logs.py, names.py, refusals.py, selection.py, state.py
   :R: ← application.py, serving.py, test_recycling.py, test_groups.py, keepers.py
   :S: ``-``

``application.py`` [S]
   :F: 守护者的装配：宿主持有的应用 :func:`daemon`，打开 daemon、看板、在场簿与每个 kernel 对象，接上监督、读数与回收器。
   :A: Serving
   :R: → contract/logs.py, names.py, refusals.py, daemon_object.py, board.py, presence.py, readings.py, recycling.py, selection.py, kernel.py, sleeps.py, code.py, process.py, supervision.py, platforms/keeper.py
   :R: ← serving.py, test_attendance.py, test_presence.py, test_recycling.py
   :S: ``-``

``keeper/`` [T]
   :F: 守护者：宿主持有的应用，以及它打开的对象、监督、读数与回收；在守护者进程里跑。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/keeper/housekeeping

``presence.py`` [S]
   :F: 在场簿：使用者对守护者说“我还在，别收”的地方（:ref:`在场：有人一直踩，就别收`）。
   :A: Seen, Arrived, Left, Presence
   :R: → refusals.py, state.py
   :R: ← attendance.py, application.py, board.py, test_attendance.py, test_mcp.py, test_presence.py, test_recycling.py
   :S: ``-``

``selection.py`` [M]
   :F: 筛选：哪些 kernel 合一个条件。人在页面上挑、回收器照策略收，问的都是这一处。
   :A: Running, Group, Filter, Pick, Sight, Household, family, household, group_of, sights_of, check, matching, due, until_next
   :R: → names.py, refusals.py, state.py
   :R: ← application.py, daemon_object.py, board.py, recycling.py, serving.py, test_recycling.py, test_selection.py
   :S: ``-``

``board.py`` [M]
   :F: 看板：各 kernel 此刻在干什么、占多少资源，一行一个，像 ``top``（:ref:`对象 board`）。
   :A: Usage, Summary, Row, Machine, Round, Board, summary_of
   :R: → refusals.py, presence.py, selection.py, state.py
   :R: ← application.py, readings.py, test_board.py, test_recycling.py
   :S: ``-``

``readings.py`` [T]
   :F: 看板的读数：照监督记下的每一生读它的边界，再读主机；一台读不出，只少它这一台。
   :A: BOARD_SECONDS, Life
   :R: → contract/logs.py, board.py, state.py, platforms/keeper.py
   :R: ← application.py, supervision.py, test_readings.py
   :S: ``-``

``hosts.py`` [T]
   :F: 宿主：连进来的是本机上的哪个进程（:ref:`在场：有人一直踩，就别收` 的“按住的是谁”）。
   :A: ``-``
   :R: → platforms/keeper.py
   :R: ← sessions.py, test_presence.py
   :S: ``-``

``recycling.py`` [T]
   :F: 自动回收：守护者里的一位客户端，照存下来的筛选（``daemon`` 的 ``recycle_when``，每组至多一条）用 ``recycle(seen=)`` 收。
   :A: ``-``
   :R: → contract/logs.py, refusals.py, selection.py, state.py
   :R: ← application.py, test_recycling.py
   :S: ``-``

``housekeeping/`` [T]
   :F: 看着大家、收没人用的：看板与读数，筛选与回收，在场簿。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/keeper/kernel_object

``state.py`` [M]
   :F: kernel 对象状态里的词与形状：看板、筛选、在场簿读它们，不必认得 Kernel 对象。
   :A: wall_clock, Word, Cell, Watch, HistoryCell, Line, Entry
   :R: → segments.py, contract/sideband.py
   :R: ← daemon_object.py, board.py, presence.py, readings.py, recycling.py, selection.py, kernel.py, notices.py, supervision.py, test_board.py, test_recycling.py, kernel_object/test_notices.py
   :S: ``-``

``kernel.py`` [L]
   :F: kernel 对象：一个 kernel 的此刻，以及几个立即返回的按钮。
   :A: Kernel
   :R: → clocks.py, contract/header.py, contract/logs.py, segments.py, estimates.py, events.py, names.py, refusals.py, contract/sideband.py, notices.py, sleeps.py, state.py, platforms/keeper.py
   :R: ← tools.py, application.py, supervision.py, test_attendance.py, test_mcp.py, test_presence.py, test_recycling.py, test_commands.py, test_letters.py, test_supervision.py, puppets.py
   :S: ``-``

``sleeps.py`` [T]
   :F: 电脑睡过的每一觉：对钟、认出刚睡过一觉、说出一段时间里睡了多久（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。
   :A: Sleep, Sleeps
   :R: → clocks.py
   :R: ← application.py, kernel.py, supervision.py, test_sleeps.py, test_asleep.py
   :S: ``-``

``notices.py`` [M]
   :F: 环境的话：一句话归哪一格，没有人读到的怎样带到下一格，读到了第几句，一个说话者在一格里说了多少。
   :A: Crossing, Heard, Correspondence
   :R: → delivery.py, events.py, names.py, state.py
   :R: ← kernel.py, kernel_object/test_notices.py
   :S: ``-``

``kernel_object/`` [T]
   :F: kernel 对象：一台 kernel 此刻的状态、它的命令，与它的几本账（环境的话、睡过的觉）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/keeper/life

``process.py`` [L]
   :F: 一个 kernel 进程：启动、执行、看一眼、重启、停下并收掉这一生、等它退出。
   :A: READY_SECONDS, SETTLE_SECONDS, LEAVE_SECONDS, FOLLOW_SECONDS, MUSTER_SECONDS, TRIAL_SECONDS, Provisions, KernelProcess
   :R: → contract/logs.py, names.py, refusals.py, contract/sideband.py, code.py, platforms/, platforms/keeper.py
   :R: ← application.py, supervision.py, test_serving.py, test_watches.py, test_code.py, test_isolation.py, test_process.py, test_supervision.py, test_groups.py
   :S: ``-``

``code.py`` [S]
   :F: kernel 用哪一份代码：守护者启动时把 ``loommux`` 留一份在自己的临时目录里，每一生都从它起；要换新的，说一声。
   :A: PACKAGE, PLACE, Code
   :R: → refusals.py
   :R: ← application.py, process.py, in_kernel/test_history.py, test_code.py, test_process.py
   :S: ``-``

``supervision.py`` [L]
   :F: 监督看已经提交的状态：看目录、为每个 kernel 对象起监督、在事务外拉起与收掉进程、让没有父亲的子 kernel 随之回收。
   :A: ``-``
   :R: → contract/logs.py, events.py, names.py, contract/sideband.py, translator.py, readings.py, kernel.py, sleeps.py, state.py, process.py, reader.py, platforms/keeper.py
   :R: ← application.py, test_recycling.py, test_isolation.py, test_groups.py
   :S: ``-``

``reader.py`` [T]
   :F: 读者：读一个 kernel 的 iopub 与 shell 两个通道，经翻译器交出事件。
   :A: ``-``
   :R: → contract/logs.py, events.py, translator.py
   :R: ← supervision.py
   :S: ``-``

``life/`` [T]
   :F: 一台 kernel 的一生：拉起、执行、收掉它的进程，听它说话，把结论提交回 kernel 对象。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/observer

``waiting.py`` [L]
   :F: 观察者自己的等：观察一个对象，给自己定唤醒条件与两个闹钟，醒来时看到发生了什么。
   :A: refused_at_door
   :R: → clocks.py, estimates.py, contract/header.py, contract/logs.py, refusals.py, segments.py, relay.py, conditions.py, page.py
   :R: ← app.py, tools.py, test_cli.py, test_mcp.py, test_routes.py, test_lamps.py, observer/test_waiting.py, test_called.py, test_delivered.py, test_recalled.py, seams/test_waiting.py
   :S: ``-``

``page.py`` [L]
   :F: 醒来那一页：一次等待交回的 ``Wakeup``，以及它在 IPython 与门上显示成的那一页。
   :A: PATROL_EVERY, Wakeup, redrawn, format_duration
   :R: → clocks.py, delivery.py, contract/logs.py, segments.py, names.py, conditions.py
   :R: ← app.py, leaving.py, tools.py, waiting.py, test_lamps.py, test_page.py, test_pictures.py, observer/test_waiting.py, test_called.py
   :S: ``-``

``conditions.py`` [M]
   :F: 唤醒条件与静默看的那几部分：kernel 对象状态上的纯函数。
   :A: as_text, main_shell_part, main_shell_settled, moment, alive, overdue, undelivered, unheard, calling, left_waiting, Continuing, watches_settled, watch_parts, is_idle, cell_finished, cell_settled, registered_by, glance_finished, watch_finished, cell_part, watch_part, glance_part
   :R: → segments.py
   :R: ← tools.py, page.py, waiting.py, test_watches.py, test_conditions.py, seams/test_waiting.py
   :S: ``-``

``relay.py`` [S]
   :F: 等着的事动了，替它往外说一层：在一格里等别的 kernel，那台在动，这一格也算动了。
   :A: INTERVAL, voice, telling
   :R: → contract/logs.py, names.py, contract/sideband.py
   :R: ← waiting.py, test_relay.py
   :S: ``-``

``observer/`` [T]
   :F: 观察者：交一格或看一眼、等它、画出醒来那一页。只经对象句柄说话，跑在哪个进程都行；不认得守护者的实现。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms

``platforms/keeper.py`` [S]
   :F: 守护者进程向操作系统要的几样：两个方向的接口，与选出本机的那几份。
   :A: Boundary, Keeper, Enclosure, here, enclosure
   :R: → linux/keeper.py, process_tree/keeper.py, systemd_scope/keeper.py, macos/keeper.py, job_object/keeper.py, windows/keeper.py
   :R: ← application.py, hosts.py, readings.py, kernel.py, process.py, supervision.py, serving.py, test_isolation.py
   :S: ``-``

``platforms/in_kernel.py`` [T]
   :F: kernel 进程向操作系统要的几样：两个方向的接口，与选出本机的那几份。
   :A: InKernel, Guard, here
   :R: → platforms/linux/in_kernel.py, process_tree/linux/in_kernel.py, systemd_scope/in_kernel.py, platforms/macos/in_kernel.py, process_tree/macos/in_kernel.py, job_object/in_kernel.py, windows/in_kernel.py
   :R: ← environment.py, history.py, lifeline.py, in_kernel/logs.py, wakeup.py
   :S: ``-``

``platforms/`` [T]
   :F: 向操作系统要的几样：Linux 的原文与各平台的译本；守护者与 kernel 里的代码经它碰操作系统。
   :A: WARDEN_FILE
   :R: → ``-``
   :R: ← process.py, platforms/linux/in_kernel.py
   :S: ``-``

## src/loommux/platforms/job_object

``job_object/in_kernel.py`` [T]
   :F: Windows 的作业对象：kernel 那一侧，留好的口。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。只用标准库。
   :A: guard_life
   :R: → windows/
   :R: ← platforms/in_kernel.py
   :S: ``-``

``job_object/keeper.py`` [T]
   :F: Windows 的作业对象：守护者那一侧，留好的口。
   :A: Job, enclose, boundary_of, settled, unstarted_reason
   :R: → windows/
   :R: ← platforms/keeper.py
   :S: ``-``

``job_object/`` [T]
   :F: 边界的留口：Windows 的作业对象（:ref:`Windows：留好的口`）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/linux

``platforms/linux/in_kernel.py`` [S]
   :F: Linux 上 kernel 进程向操作系统要的设施：原文。接口与每一项的意思在 ``platforms/in_kernel.py`` 的 ``InKernel``。
   :A: launched_environment, before_fork, log_descriptor, wait_writable, wake_on_signal, watch_keeper, start_warden, note_warden
   :R: → platforms/
   :R: ← platforms/in_kernel.py, platforms/macos/in_kernel.py, process_tree/linux/in_kernel.py, process_tree/macos/in_kernel.py, systemd_scope/in_kernel.py
   :S: ``-``

``linux/keeper.py`` [S]
   :F: Linux 上守护者向操作系统要的设施：原文。
   :A: gone, exit_descriptor, exit_code, interrupt, kill, cwd, client_at, transport, hand_over, dump_stacks_on_request, unmet
   :R: → ``-``
   :R: ← platforms/keeper.py, macos/keeper.py, test_linux_keeper.py
   :S: ``-``

``platforms/linux/`` [T]
   :F: Linux 的设施：原文。别的操作系统照这里的意思译；每一生的边界是另一个方向（``systemd_scope``、``process_tree``）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/macos

``macos/keeper.py`` [T]
   :F: macOS 上守护者向操作系统要的设施：译本。
   :A: exit_descriptor, cwd, client_at, unmet
   :R: → linux/keeper.py
   :R: ← platforms/keeper.py, test_keeper.py
   :S: ``-``

``platforms/macos/in_kernel.py`` [T]
   :F: macOS 上 kernel 进程向操作系统要的设施：译本。
   :A: launched_environment
   :R: → platforms/linux/in_kernel.py
   :R: ← platforms/in_kernel.py
   :S: ``-``

``platforms/macos/`` [T]
   :F: macOS 的设施：译本。与 Linux 一样的几样直接引用原文，不一样的照原文的意思译（:ref:`macOS 的译本`）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/process_tree

``process_tree/keeper.py`` [S]
   :F: 进程组加进程树：守护者那一侧，Linux 与 macOS 共用。
   :A: ProcessTree, enclose, boundary_of, settled, unstarted_reason
   :R: → ``-``
   :R: ← platforms/keeper.py, test_keeper.py, test_process_tree.py
   :S: ``-``

``process_tree/`` [T]
   :F: 边界的译本：进程组加以 kernel 为根的进程树（:ref:`进程树在 Linux 上`、:ref:`macOS 的译本`）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/process_tree/linux

``linux/warden.py`` [S]
   :F: 进程树在 Linux 上的守夜人：守护者不在了，这一生自己收掉。
   :A: started, reap
   :R: → ``-``
   :R: ← process_tree/linux/in_kernel.py, test_process_tree.py
   :S: ``-``

``process_tree/linux/in_kernel.py`` [T]
   :F: 进程树在 Linux 上：kernel 那一侧，起这一生的守夜人。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。
   :A: guard_life
   :R: → platforms/linux/in_kernel.py, linux/warden.py
   :R: ← platforms/in_kernel.py
   :S: ``-``

``process_tree/linux/`` [T]
   :F: 进程树在 Linux 上的那一半：kernel 一侧与守夜人，pidfd 等退出、读 ``/proc`` 列进程（:ref:`进程树在 Linux 上`）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/process_tree/macos

``macos/warden.py`` [S]
   :F: 进程树在 macOS 上的守夜人：守护者不在了，这一生自己收掉。
   :A: reap
   :R: → ``-``
   :R: ← process_tree/macos/in_kernel.py, test_in_kernel.py
   :S: ``-``

``process_tree/macos/in_kernel.py`` [T]
   :F: 进程树在 macOS 上：kernel 那一侧，起这一生的守夜人。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。
   :A: guard_life
   :R: → platforms/linux/in_kernel.py, macos/warden.py
   :R: ← platforms/in_kernel.py
   :S: ``-``

``process_tree/macos/`` [T]
   :F: 进程树在 macOS 上的那一半：kernel 一侧与守夜人，kqueue 等退出、``ps`` 列进程（:ref:`macOS 的译本`）。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/systemd_scope

``systemd_scope/keeper.py`` [S]
   :F: systemd 的 scope：守护者那一侧，边界的原文。
   :A: SCOPE, Scope, enclose, boundary_of, settled, unstarted_reason
   :R: → ``-``
   :R: ← platforms/keeper.py, test_process.py, test_lifeline.py, test_systemd_scope.py
   :S: ``-``

``systemd_scope/in_kernel.py`` [T]
   :F: systemd 的 scope：kernel 那一侧，起这一生的守夜人。接口与意思在 ``platforms/in_kernel.py`` 的 ``Guard``。
   :A: guard_life
   :R: → platforms/linux/in_kernel.py, systemd_scope/warden.py
   :R: ← platforms/in_kernel.py
   :S: ``-``

``systemd_scope/warden.py`` [T]
   :F: systemd 的 scope 的守夜人：守护者不在了，这一生自己收掉。
   :A: reap
   :R: → ``-``
   :R: ← systemd_scope/in_kernel.py
   :S: ``-``

``systemd_scope/`` [T]
   :F: 边界的原文：systemd 用户实例的 scope，一生一个 cgroup（:ref:`一生一个 cgroup`）。只在 Linux 上。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## src/loommux/platforms/windows

``windows/`` [T]
   :F: Windows 的设施：留好的口。接口的每一项都在，签名对得上；拉起 kernel 时说还没有译本（:ref:`Windows：留好的口`）。
   :A: UNTRANSLATED
   :R: → ``-``
   :R: ← job_object/in_kernel.py, job_object/keeper.py, windows/in_kernel.py, windows/keeper.py
   :S: ``-``

``windows/in_kernel.py`` [T]
   :F: Windows 上 kernel 进程向操作系统要的几样：留好的口。
   :A: launched_environment, before_fork, log_descriptor, wait_writable, wake_on_signal
   :R: → windows/
   :R: ← platforms/in_kernel.py
   :S: ``-``

``windows/keeper.py`` [S]
   :F: Windows 上守护者向操作系统要的设施：留好的口。
   :A: gone, exit_code, exit_descriptor, interrupt, kill, cwd, client_at, transport, hand_over, dump_stacks_on_request, unmet
   :R: → windows/
   :R: ← platforms/keeper.py
   :S: ``-``

## tests

``tests/conftest.py`` [T]
   :F: 全部测试共用的配置：守卫、后端与托管守护者的夹具。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

## tests/cli

``cli/conftest.py`` [T]
   :F: 命令行与守护进程的入口（``cli.py``、``serving.py``、``__main__.py``）：同一个程序的两头。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_cli.py`` [L]
   :F: 命令行（:ref:`命令行`）：一位信使，每次调用一个请求。
   :A: ``-``
   :R: → configs.py, gates.py, project.py, loommux/, cli.py, serving.py, config.py, contract/header.py, names.py, waiting.py
   :R: ← ``-``
   :S: ``-``

``test_serving.py`` [L]
   :F: 守护进程的入口：``serve --port 0 --announce`` 由系统挑端口，开始听以后报一行实际地址（:ref:`托管`）。
   :A: ``-``
   :R: → procfs.py, configs.py, logbook.py, machines.py, loommux/, serving.py, process.py
   :R: ← ``-``
   :S: ``-``

## tests/contract

``contract/conftest.py`` [T]
   :F: 约定这一家（``src/loommux/contract``）：两边照着说话的那些字。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_clocks.py`` [T]
   :F: 两只钟：两次读数之间睡了多久，与跑了的时间里干活的有多少（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。
   :A: ``-``
   :R: → clockwork.py, clocks.py
   :R: ← ``-``
   :S: ``-``

``test_config.py`` [S]
   :F: 配置目录：往上找最近的 ``.loommux/``，普通名字就是设置，写错不启动；``init`` 写出的示例出自同一份声明。
   :A: ``-``
   :R: → config.py
   :R: ← ``-``
   :S: ``-``

``test_delivery.py`` [T]
   :F: 交付规则：看得见的字、o200k 的 token 数与上界、提示语（:ref:`醒来那一页`）。
   :A: ``-``
   :R: → delivery.py
   :R: ← ``-``
   :S: ``-``

``test_estimates.py`` [T]
   :F: 两个预估（``contract/estimates.py``）：没写时取什么，写没写怎样记着，安静那一道什么时候不听。
   :A: ``-``
   :R: → contract/header.py, estimates.py
   :R: ← ``-``
   :S: ``-``

``contract/test_header.py`` [T]
   :F: 格子头的语法：哪些说法、写错了说在哪里、各个读者收哪几个（:ref:`loommux 规格::格子头`）。
   :A: ``-``
   :R: → contract/header.py
   :R: ← ``-``
   :S: ``-``

``contract/test_logs.py`` [M]
   :F: 日志的约定：事件只有目录里的一份说法，一条记录两种写法，读回来还是同一条。
   :A: ``-``
   :R: → logbook.py, project.py, contract/logs.py
   :R: ← ``-``
   :S: ``-``

``test_names.py`` [T]
   :F: kernel 的号怎样写（``contract/names.py``）：组里的号是父号接上它在父号名下的序数（:ref:`号与描述：号不变，描述可改`）。
   :A: ``-``
   :R: → names.py
   :R: ← ``-``
   :S: ``-``

``test_refusals.py`` [T]
   :F: 拒收的话：守卫说的原话认得回它的代码，日志照代码记（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
   :A: ``-``
   :R: → refusals.py
   :R: ← ``-``
   :S: ``-``

``test_segments.py`` [T]
   :F: 一格的输出是一串分段：并进的规则，终端与按块的两种取法（:ref:`存：一串分段`、:ref:`取：各扇门各取所需`）。
   :A: ``-``
   :R: → segments.py
   :R: ← ``-``
   :S: ``-``

``test_translator.py`` [M]
   :F: 读者的翻译：拿消息字典直接喂 Translator，核对译出的事件（:ref:`读者的翻译`、:ref:`存：一串分段`）。
   :A: ``-``
   :R: → contract/sideband.py, events.py, segments.py, translator.py
   :R: ← ``-``
   :S: ``-``

## tests/door

``door/conftest.py`` [T]
   :F: 门这一家（``src/loommux/door``）：HTTP 的路由、MCP 门、页面取历史的那一条、替人按住。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_attendance.py`` [T]
   :F: 门替人按住一台 kernel：连接开着算一处，怎样断开都松手，说得出为什么（:ref:`在场：有人一直踩，就别收`）。
   :A: ``-``
   :R: → becoming.py, names.py, attendance.py, sessions.py, application.py, presence.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_history_page.py`` [S]
   :F: 历史里一格的那一页（:ref:`每一格的状态与时刻：覆盖之前留下`）：下一格交进来以后画出的，与当时交到 Agent 眼前的逐字相同。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, histories.py, keepers.py, logbook.py, puppets.py, loommux/, segments.py
   :R: ← ``-``
   :S: ``-``

``door/test_logs.py`` [S]
   :F: 门写下的日志：请求经哪扇门来、门自己拒了什么，MCP 会话对面是谁（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。
   :A: ``-``
   :R: → keepers.py, logbook.py
   :R: ← ``-``
   :S: ``-``

``test_mcp.py`` [L]
   :F: MCP 门（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`）：会话记得默认，流开着就替会话按住默认的那一台。
   :A: ``-``
   :R: → doors.py, becoming.py, gates.py, keepers.py, loommux/, names.py, tools.py, sessions.py, presence.py, kernel.py, waiting.py
   :R: ← ``-``
   :S: ``-``

``test_routes.py`` [M]
   :F: 门（:ref:`门`）：三条路由替隔着网络的读者等，交回醒来那一页。
   :A: ``-``
   :R: → becoming.py, gates.py, keepers.py, loommux/, app.py, waiting.py
   :R: ← ``-``
   :S: ``-``

## tests/in_kernel

``in_kernel/conftest.py`` [T]
   :F: kernel 里这一家（``src/loommux/in_kernel``）：使用者写格子时碰得到的，与替它记录、收尾的那些扩展。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_expectation.py`` [T]
   :F: 交格子时说的两个预估随 execute_request 交进 kernel（:ref:`期限往里说一层`）。
   :A: ``-``
   :R: → keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``in_kernel/test_header.py`` [T]
   :F: kernel 里怎样化掉格子头：换成一个空行，行号不变，下一行的 cell magic 照常开头（:ref:`loommux 规格::格子头`）。
   :A: ``-``
   :R: → in_kernel/header.py
   :R: ← ``-``
   :S: ``-``

``in_kernel/test_history.py`` [M]
   :F: kernel 里的记录器（``loommux.in_kernel.history``）：每一格的完整输出写进这一生的历史库，一串分段的 JSON。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, keepers.py, logbook.py, project.py, loommux/, code.py
   :R: ← ``-``
   :S: ``-``

``test_interrupt.py`` [S]
   :F: 中断只打前台（:ref:`中断只打前台`），落在开头钩子里的也算（:ref:`落在开头钩子里的中断`）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_life_history.py`` [S]
   :F: 每一生一个历史库（:ref:`这一生的历史`）：kernel 的输入写进这一生自己的库，这一生结束时删掉。
   :A: ``-``
   :R: → becoming.py, cells.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``in_kernel/test_logs.py`` [S]
   :F: kernel 这一侧的日志：经一根管道交给守护者，管道满了、断了都不碍使用者的事。
   :A: ``-``
   :R: → becoming.py, keepers.py, logbook.py, loommux/, delivery.py, in_kernel/logs.py
   :R: ← ``-``
   :S: ``-``

``test_look.py`` [S]
   :F: 看一眼（:ref:`看一眼：不走格子的一扇门`）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``in_kernel/test_notices.py`` [S]
   :F: 环境的话从哪里来（:ref:`环境的话：信封、上界与来源`）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_pager.py`` [T]
   :F: ``obj?`` 与 ``obj??`` 的说明交到那一页（loommux#014）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → cells.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_reply.py`` [S]
   :F: 回执一定发出（:ref:`回执一定发出`）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, histories.py, keepers.py, logbook.py, loommux/, reply.py, interrupt.py
   :R: ← ``-``
   :S: ``-``

``test_underscore.py`` [S]
   :F: kernel 里：不进历史的执行只显示值，不记下它（:ref:`看一眼：不走格子的一扇门`）。
   :A: ``-``
   :R: → underscore.py
   :R: ← ``-``
   :S: ``-``

``test_verbatim.py`` [T]
   :F: 交来的源码原样执行：IPython 的会话提示符剥离不改写 cell magic 的正文与字符串。
   :A: ``-``
   :R: → becoming.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

## tests/in_kernel/prelude

``test_heredoc.py`` [M]
   :F: heredoc：``f(<<PATCH)`` 把下面一段文字原样当作一个 ``str``。
   :A: ``-``
   :R: → becoming.py, keepers.py, loommux/, in_kernel/header.py, heredoc.py
   :R: ← ``-``
   :S: ``-``

``test_kernels.py`` [M]
   :F: kernel 里的 Kernels（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`）：连回守护者，管别的 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, keepers.py, loommux/, kernels.py
   :R: ← ``-``
   :S: ``-``

``test_outputs.py`` [S]
   :F: ``Out``：kernel 里读这一生每一格的输出。起真实的守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, keepers.py, loommux/, history.py, outputs.py
   :R: ← ``-``
   :S: ``-``

``test_watches.py`` [M]
   :F: kernel 里的监视（:ref:`loommux 规格::kernel 里`）：出错、取消、返回值、同名再登记与约错时间。起真守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, cells.py, gates.py, keepers.py, logbook.py, loommux/, watches.py, process.py, conditions.py
   :R: ← ``-``
   :S: ``-``

## tests/journeys

``journeys/conftest.py`` [T]
   :F: 旅程：照使用者的样子从头走到尾，只留两条：托管的那条故事，装好分发物再用它。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_story.py`` [T]
   :F: 旅程进门禁：子进程跑 story/journey.py（与 just story 同一个入口），每一幕带断言，非零退出就把它说的交出来。
   :A: ``-``
   :R: → project.py
   :R: ← ``-``
   :S: ``-``

``test_wheel.py`` [T]
   :F: 发出去的 wheel：装进工作台外一个全新的环境，起得来守护进程，交得了一格；带着的 shellwork 照 README 的开机文件开机就在。
   :A: ``-``
   :R: → project.py
   :R: ← ``-``
   :S: ``-``

## tests/keeper

``keeper/conftest.py`` [T]
   :F: 守护者这一家（``src/loommux/keeper``），照源码分三组。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_groups.py`` [S]
   :F: 一组 kernel（:ref:`一组 kernel：号就是组，回收带走子树`）：号就是组，回收带走子树；号按申请的先后发，只用一次。
   :A: ``-``
   :R: → becoming.py, keepers.py, logbook.py, loommux/, refusals.py, daemon_object.py, process.py, supervision.py
   :R: ← ``-``
   :S: ``-``

``test_hosting.py`` [T]
   :F: 在 IPython 里托管守护者：Hypermorph 的 Workbench 进入 ``loommux.daemon``（docs/how-to/host.rst）。
   :A: ``-``
   :R: → procfs.py, becoming.py, loommux/
   :R: ← ``-``
   :S: ``-``

``keeper/test_logs.py`` [T]
   :F: 守护者一侧写下的日志：kernel 对象上发生的事，一台的一生与守护者自己的收场。
   :A: ``-``
   :R: → becoming.py, keepers.py, logbook.py, puppets.py, loommux/, contract/logs.py, events.py, attendance.py
   :R: ← ``-``
   :S: ``-``

## tests/keeper/housekeeping

``test_board.py`` [M]
   :F: 看板：投影怎样成行，读数怎样按第几次拉起落到行上（:ref:`对象 board`）。
   :A: ``-``
   :R: → becoming.py, puppets.py, events.py, board.py, state.py
   :R: ← ``-``
   :S: ``-``

``test_presence.py`` [S]
   :F: 在场簿（:ref:`在场：有人一直踩，就别收`）：结束了的 kernel 的声明随之删去，新申请的号从没声明开始。
   :A: ``-``
   :R: → becoming.py, names.py, application.py, hosts.py, presence.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_readings.py`` [S]
   :F: 看板的读数：这一生的 cgroup 的工作集；一台读不出，只淹这一台。
   :A: ``-``
   :R: → becoming.py, cells.py, configs.py, keepers.py, logbook.py, loommux/, readings.py
   :R: ← ``-``
   :S: ``-``

``test_recycling.py`` [M]
   :F: 自动回收：回收器怎样照看板与存下来的筛选收，看板的 select 怎样挑（:ref:`最后操作与回收`）。
   :A: ``-``
   :R: → becoming.py, keepers.py, logbook.py, puppets.py, events.py, names.py, refusals.py, application.py, daemon_object.py, board.py, presence.py, recycling.py, selection.py, kernel.py, state.py, supervision.py
   :R: ← ``-``
   :S: ``-``

``test_selection.py`` [S]
   :F: 筛选（:ref:`最后操作与回收`与“在场”）：哪些行合一个条件，下一行什么时候合上。用固定时间测。
   :A: ``-``
   :R: → refusals.py, selection.py
   :R: ← ``-``
   :S: ``-``

## tests/keeper/kernel_object

``test_commands.py`` [M]
   :F: kernel 对象的命令：各在什么状态按得、按不得时守卫的原话，交格子时读格子头，哪些算一次操作。
   :A: ``-``
   :R: → puppets.py, events.py, refusals.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``kernel_object/test_history.py`` [M]
   :F: kernel 对象的只读命令 ``history`` 与 ``contents``：翻这一生的历史（:ref:`历史`）。
   :A: ``-``
   :R: → becoming.py, cells.py, histories.py, keepers.py, puppets.py, states.py, loommux/, events.py
   :R: ← ``-``
   :S: ``-``

``test_letters.py`` [M]
   :F: 寄给一台 kernel 的信，与没人读过就过去的一格：下一格那一页替它们说。
   :A: ``-``
   :R: → puppets.py, states.py, delivery.py, events.py, refusals.py, kernel.py
   :R: ← ``-``
   :S: ``-``

``test_lives.py`` [S]
   :F: 一生的起落：重启、回收、自己退出、没能启动，没跑完的当场记为丢了，旧一生迟到的话不算数。
   :A: ``-``
   :R: → puppets.py, events.py
   :R: ← ``-``
   :S: ``-``

``kernel_object/test_notices.py`` [M]
   :F: 环境的话在 kernel 对象上怎样收：没有格子在跑时进信箱，每个说话的人在一格里有上界（:ref:`环境的话的上界`）。
   :A: ``-``
   :R: → puppets.py, states.py, delivery.py, events.py, notices.py, state.py
   :R: ← ``-``
   :S: ``-``

``test_sleeps.py`` [M]
   :F: 电脑睡着的那一段：认得出哪一格跨过了它，开始、干活、睡着三样各是各的（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。
   :A: ``-``
   :R: → becoming.py, clockwork.py, gates.py, keepers.py, logbook.py, puppets.py, loommux/, clocks.py, contract/logs.py, events.py, sleeps.py
   :R: ← ``-``
   :S: ``-``

``test_slots.py`` [M]
   :F: 格子与一眼的槽位：一次只放一格，新的覆盖旧的；产出原样留着，每来一截只追加一截（:ref:`kernel 对象只放此刻`）。
   :A: ``-``
   :R: → puppets.py, states.py, events.py, segments.py
   :R: ← ``-``
   :S: ``-``

``test_watch_slots.py`` [M]
   :F: 监视在 kernel 对象上的槽位：登记、约定与改约，结局归哪一格，什么时候退场（:ref:`kernel 对象只放此刻`）。
   :A: ``-``
   :R: → puppets.py, events.py
   :R: ← ``-``
   :S: ``-``

## tests/keeper/life

``test_code.py`` [M]
   :F: kernel 用哪一份代码：守护者启动时留下的那一份；源码树后来怎样变都不影响它，说一声才换；kernel 派生的进程照旧读源码树。
   :A: ``-``
   :R: → procfs.py, becoming.py, cells.py, keepers.py, logbook.py, project.py, loommux/, refusals.py, code.py, process.py
   :R: ← ``-``
   :S: ``-``

``test_environment.py`` [S]
   :F: 每一生的环境：守护者交给它的号与地址，颜色与分页那几项，kernel 对象上它的版本、此刻的工作目录与起始目录。
   :A: ``-``
   :R: → becoming.py, cells.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_isolation.py`` [M]
   :F: 一台出错，只淹这一台：kernel 发来的消息逐条防着，读者与看护里没想到的错只结束那一台的这一生。
   :A: ``-``
   :R: → procfs.py, becoming.py, keepers.py, logbook.py, loommux/, contract/sideband.py, process.py, supervision.py, platforms/keeper.py
   :R: ← ``-``
   :S: ``-``

``test_process.py`` [L]
   :F: 一生一个 cgroup：kernel 派生的进程，逃出进程组的也在这一生结束时收掉。
   :A: ``-``
   :R: → procfs.py, becoming.py, cells.py, keepers.py, logbook.py, loommux/, process.py, code.py, systemd_scope/keeper.py
   :R: ← ``-``
   :S: ``-``

``test_supervision.py`` [S]
   :F: 监督看已经提交的状态（:ref:`监督看已经提交的状态`）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → becoming.py, keepers.py, logbook.py, loommux/, contract/logs.py, kernel.py, process.py
   :R: ← ``-``
   :S: ``-``

## tests/observer

``observer/conftest.py`` [T]
   :F: 观察者这一家（``src/loommux/observer``）：等待与它的闹钟、唤醒的条件、醒来那一页怎样画、动静怎样往外说。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_cell_watches.py`` [S]
   :F: cell 等这一格登记的监视、格子头（:ref:`格子头：提交与等待写在一起`）：起真实的守护者与 kernel。
   :A: ``-``
   :R: → keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_conditions.py`` [M]
   :F: 唤醒的条件：什么算等到了，哪一部分算动静。都是状态的纯函数（:ref:`loommux 规格::观察者的等`）。
   :A: ``-``
   :R: → states.py, segments.py, conditions.py
   :R: ← ``-``
   :S: ``-``

``test_lamps.py`` [M]
   :F: 醒来那一页替监视亮的灯、送的信：过了约定还在跑的亮 ``⏰``，自己结束的以 ``📬`` 送一次。
   :A: ``-``
   :R: → states.py, delivery.py, waiting.py, page.py
   :R: ← ``-``
   :S: ``-``

``observer/test_logs.py`` [S]
   :F: 观察者写下的日志：每次 ``cell``、``look``、``wait`` 一行，带着闹钟与结局；被拒的说为什么。
   :A: ``-``
   :R: → keepers.py, logbook.py, loommux/, contract/header.py
   :R: ← ``-``
   :S: ``-``

``test_omitted.py`` [T]
   :F: 输出超了上界时的提示语，照它写的做就拿得回原文（:ref:`交付：产出原样，交到读的人眼前那一次有上界`）。
   :A: ``-``
   :R: → cells.py, keepers.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_page.py`` [L]
   :F: 醒来那一页怎样画：第一行是元信息，产出原样，超了上界换成提示语，每个监视一段（:ref:`loommux 规格::醒来那一页`）。
   :A: ``-``
   :R: → states.py, delivery.py, page.py
   :R: ← ``-``
   :S: ``-``

``test_pictures.py`` [S]
   :F: 醒来那一页上的图：终端那一页写占位符，按块的那一页里图自成一块，一格整段去留时图跟着走。
   :A: ``-``
   :R: → states.py, segments.py, page.py
   :R: ← ``-``
   :S: ``-``

``test_relay.py`` [S]
   :F: 等着的事动了，往外说一层：等它的那一格、那个监视也算动了（:ref:`动静往外说一层`）。
   :A: ``-``
   :R: → gates.py, keepers.py, loommux/, contract/logs.py, names.py, contract/sideband.py, relay.py
   :R: ← ``-``
   :S: ``-``

``observer/test_waiting.py`` [S]
   :F: 等待的四种醒法，与格子头写错时在交之前就拒（:ref:`loommux 规格::观察者的等`）。
   :A: ``-``
   :R: → becoming.py, estimates.py, waiting.py, page.py
   :R: ← ``-``
   :S: ``-``

## tests/platforms

``platforms/conftest.py`` [T]
   :F: 平台这一家（``src/loommux/platforms``）：几种边界收得掉什么，守夜人在守护者退出时收掉这一生。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_lifeline.py`` [M]
   :F: 守护者不在了，这一生自己收掉：守夜人等守护者退出，删掉这一生的目录，写 ``cgroup.kill``。
   :A: ``-``
   :R: → procfs.py, becoming.py, cells.py, configs.py, keepers.py, loommux/, names.py, systemd_scope/keeper.py
   :R: ← ``-``
   :S: ``-``

``test_linux_keeper.py`` [T]
   :F: Linux 的设施（``platforms/linux/keeper.py``）：按号发信号的出口拒收不指一个进程的号。
   :A: ``-``
   :R: → linux/keeper.py
   :R: ← ``-``
   :S: ``-``

``test_process_tree.py`` [L]
   :F: 进程树（``platforms/process_tree``）在 Linux 上：守护者一侧的边界，kernel 一侧与守夜人。
   :A: ``-``
   :R: → procfs.py, process_tree/keeper.py, linux/warden.py
   :R: ← ``-``
   :S: ``-``

``test_process_tree_life.py`` [S]
   :F: 以进程树为界托管一生：没有 systemd 用户实例的 Linux 上照样拉起、交格子、收得掉逃出进程组的后代。
   :A: ``-``
   :R: → procfs.py, becoming.py, cells.py, configs.py, keepers.py, machines.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_systemd_scope.py`` [S]
   :F: systemd 的 scope（``platforms/systemd_scope/keeper.py``）：守护者一侧的边界自己答应的几样。
   :A: ``-``
   :R: → systemd_scope/keeper.py
   :R: ← ``-``
   :S: ``-``

## tests/platforms/macos

``processes.py`` [T]
   :F: macOS 的测试按记号认进程、有界地等：测试起的“kernel”派生以秒数为记号的进程，收没收掉看它们还在不在。
   :A: ``-``
   :R: → ``-``
   :R: ← test_in_kernel.py, test_keeper.py, test_life.py
   :S: ``-``

``test_in_kernel.py`` [S]
   :F: macOS 上 kernel 一侧的译本与守夜人：在 macOS 上真跑。
   :A: ``-``
   :R: → processes.py, macos/warden.py
   :R: ← ``-``
   :S: ``-``

``test_keeper.py`` [S]
   :F: macOS 上守护者一侧：设施的译本与进程树的边界，在 macOS 上真跑。
   :A: ``-``
   :R: → processes.py, macos/keeper.py, process_tree/keeper.py
   :R: ← ``-``
   :S: ``-``

``test_life.py`` [S]
   :F: 装好的 loommux 托管一生：拉起、交格子、工作目录、看板、中断只打前台、重启、回收，守护者停下或被杀时这一生随之收掉。
   :A: ``-``
   :R: → processes.py
   :R: ← ``-``
   :S: ``-``

## tests/repository

``repository/conftest.py`` [T]
   :F: 查仓库自己的：包之间的导入方向、公开的名字、声明的依赖、运行时副本的账本、别的平台的类型检查。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_dependencies.py`` [T]
   :F: 声明的依赖：发出去的元数据只写第三方依赖，副本要的都声明了；工作台里用的是活的上游，不是副本。
   :A: ``-``
   :R: → project.py
   :R: ← ``-``
   :S: ``-``

``test_homes.py`` [M]
   :F: 放错了当场说（:ref:`放错了当场说`）：在一个假的小项目里扮几种新人，看 ``homes`` 说什么、不说什么。
   :A: ``-``
   :R: → homes.py, project.py
   :R: ← ``-``
   :S: ``-``

``test_organization.py`` [T]
   :F: 代码组织：包之间谁认识谁，每个入口开机时实际加载了什么（:ref:`由什么守着`）。
   :A: ``-``
   :R: → project.py, launch.py, loommux/
   :R: ← ``-``
   :S: ``-``

``test_package.py`` [T]
   :F: 包的公开名字：导入子模块不改变它们指的东西。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_platforms.py`` [T]
   :F: 平台：每个平台的那一份跟上原文的接口，核心代码不用只有某个平台才有的接口。
   :A: ``-``
   :R: → project.py
   :R: ← ``-``
   :S: ``-``

``test_vendor.py`` [T]
   :F: 运行时副本（``vendor/``）：与账本逐一相符，副本之间的导入落在副本里，git 不忽略其中任何一个文件。
   :A: ``-``
   :R: → project.py
   :R: ← ``-``
   :S: ``-``

## tests/seams

``seams/conftest.py`` [T]
   :F: 接缝：守护者与观察者互不认识，靠同一份状态的形状对上。这里核对它们真的合得上。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``

``test_asleep.py`` [T]
   :F: 电脑睡过一觉，从守护者记下到读的人看见：醒来那一页与请求那一行（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。
   :A: ``-``
   :R: → becoming.py, clockwork.py, logbook.py, puppets.py, loommux/, clocks.py, contract/logs.py, events.py, sleeps.py
   :R: ← ``-``
   :S: ``-``

``test_called.py`` [M]
   :F: 有话到了就先回来：等着的那台 kernel 上来了没读过的、叫人的话，等待就醒。
   :A: ``-``
   :R: → becoming.py, puppets.py, states.py, events.py, waiting.py, page.py
   :R: ← ``-``
   :S: ``-``

``test_delivered.py`` [T]
   :F: 那一页画出了什么，kernel 对象记得：送到的信不再送，没人读过的一格记着欠一页。
   :A: ``-``
   :R: → becoming.py, puppets.py, events.py, waiting.py
   :R: ← ``-``
   :S: ``-``

``test_recalled.py`` [S]
   :F: 从历史里画出的那一页：槽位已经是别人的了，照守护者记下的历史画出自己那一格（:ref:`每一格的状态与时刻：覆盖之前留下`）。
   :A: ``-``
   :R: → becoming.py, histories.py, puppets.py, events.py, waiting.py
   :R: ← ``-``
   :S: ``-``

``seams/test_waiting.py`` [S]
   :F: 等一台真的 kernel 对象：主壳此刻的这一格、点名的监视、还在启动与重启（:ref:`loommux 规格::观察者的等`）。
   :A: ``-``
   :R: → becoming.py, puppets.py, events.py, conditions.py, waiting.py
   :R: ← ``-``
   :S: ``-``

## tests/support

``becoming.py`` [T]
   :F: 等一个活对象变成某个样子：kernel、看板、在场簿都是活对象，等法只有一种（:ref:`共用的夹具`）。
   :A: ``-``
   :R: → ``-``
   :R: ← test_attendance.py, test_history_page.py, test_mcp.py, test_routes.py, test_heredoc.py, test_kernels.py, test_outputs.py, test_watches.py, in_kernel/test_history.py, test_interrupt.py, test_life_history.py, in_kernel/test_logs.py, test_look.py, in_kernel/test_notices.py, test_reply.py, test_verbatim.py, test_board.py, test_presence.py, test_readings.py, test_recycling.py, kernel_object/test_history.py, test_sleeps.py, test_code.py, test_environment.py, test_isolation.py, test_process.py, test_supervision.py, test_groups.py, test_hosting.py, keeper/test_logs.py, observer/test_waiting.py, test_lifeline.py, test_process_tree_life.py, test_asleep.py, test_called.py, test_delivered.py, test_recalled.py, seams/test_waiting.py, keepers.py
   :S: ``-``

``keepers.py`` [S]
   :F: 在测试进程里托管守护者：Runtime、守护者与本地客户端，要时连同它前面的门；以及领一台空闲的 kernel。
   :A: ``-``
   :R: → doors.py, becoming.py, loommux/, daemon_object.py
   :R: ← test_history_page.py, door/test_logs.py, test_mcp.py, test_routes.py, test_heredoc.py, test_kernels.py, test_outputs.py, test_watches.py, test_expectation.py, in_kernel/test_history.py, test_interrupt.py, test_life_history.py, in_kernel/test_logs.py, test_look.py, in_kernel/test_notices.py, test_pager.py, test_reply.py, test_verbatim.py, test_readings.py, test_recycling.py, kernel_object/test_history.py, test_sleeps.py, test_code.py, test_environment.py, test_isolation.py, test_process.py, test_supervision.py, test_groups.py, keeper/test_logs.py, test_cell_watches.py, observer/test_logs.py, test_omitted.py, test_relay.py, test_lifeline.py, test_process_tree_life.py
   :S: ``-``

``cells.py`` [T]
   :F: 往真 kernel 交一格，要它跑完。
   :A: ``-``
   :R: → loommux/
   :R: ← test_history_page.py, test_kernels.py, test_outputs.py, test_watches.py, in_kernel/test_history.py, test_interrupt.py, test_life_history.py, test_look.py, in_kernel/test_notices.py, test_pager.py, test_reply.py, test_readings.py, kernel_object/test_history.py, test_code.py, test_environment.py, test_process.py, test_omitted.py, test_lifeline.py, test_process_tree_life.py
   :S: ``-``

``logbook.py`` [T]
   :F: 日志的记录：``caplog`` 里 loommux 自己的事件（``event`` 与 ``fields`` 是 ``contract/logs.py`` 定的形状），或当场造一条。
   :A: ``-``
   :R: → contract/logs.py
   :R: ← test_serving.py, contract/test_logs.py, test_history_page.py, door/test_logs.py, test_watches.py, in_kernel/test_history.py, in_kernel/test_logs.py, test_reply.py, test_readings.py, test_recycling.py, test_sleeps.py, test_code.py, test_isolation.py, test_process.py, test_supervision.py, test_groups.py, keeper/test_logs.py, observer/test_logs.py, test_asleep.py
   :S: ``-``

``puppets.py`` [T]
   :F: 没有进程的 kernel 对象，由测试推着走：在本地 Runtime 里打开，没有监督。
   :A: ``-``
   :R: → events.py, kernel.py
   :R: ← test_history_page.py, test_board.py, test_recycling.py, test_commands.py, kernel_object/test_history.py, test_letters.py, test_lives.py, kernel_object/test_notices.py, test_sleeps.py, test_slots.py, test_watch_slots.py, keeper/test_logs.py, test_asleep.py, test_called.py, test_delivered.py, test_recalled.py, seams/test_waiting.py
   :S: ``-``

``gates.py`` [T]
   :F: 闸门：kernel 里的一格等测试打开的一扇门，“什么时候放它走”由测试决定，不靠它睡多久。
   :A: ``-``
   :R: → ``-``
   :R: ← test_cli.py, test_history_page.py, test_mcp.py, test_routes.py, test_kernels.py, test_outputs.py, test_watches.py, in_kernel/test_history.py, test_interrupt.py, test_look.py, test_reply.py, test_sleeps.py, test_relay.py
   :S: ``-``

``project.py`` [T]
   :F: 项目根与源码在哪里，以及一份改得动的源码。
   :A: ``-``
   :R: → ``-``
   :R: ← test_cli.py, contract/test_logs.py, in_kernel/test_history.py, test_story.py, test_wheel.py, test_code.py, test_dependencies.py, test_homes.py, test_organization.py, test_platforms.py, test_vendor.py
   :S: ``-``

``states.py`` [T]
   :F: 手写的一台 kernel 的状态：唤醒的条件与醒来那一页都是状态的纯函数，测它们不必有 kernel。
   :A: ``-``
   :R: → ``-``
   :R: ← kernel_object/test_history.py, test_letters.py, kernel_object/test_notices.py, test_slots.py, test_conditions.py, test_lamps.py, test_page.py, test_pictures.py, test_called.py
   :S: ``-``

``procfs.py`` [T]
   :F: 从 /proc、cgroup 与 systemd 用户实例看测试起的进程与 scope：回收、守夜人这些测试要看的外部状态。
   :A: ``-``
   :R: → ``-``
   :R: ← test_serving.py, test_code.py, test_isolation.py, test_process.py, test_hosting.py, test_lifeline.py, test_process_tree.py, test_process_tree_life.py
   :S: ``-``

``configs.py`` [T]
   :F: 起守护进程用的临时配置目录（:ref:`配置：往上找最近的 .loommux/`）。
   :A: ``-``
   :R: → ``-``
   :R: ← test_cli.py, test_serving.py, test_readings.py, test_lifeline.py, test_process_tree_life.py
   :S: ``-``

``histories.py`` [T]
   :F: 这一生的历史库：照 IPython 的表写一个，或等 kernel 里的记录线程写下一格（:ref:`这一生的历史`）。
   :A: ``-``
   :R: → ``-``
   :R: ← test_history_page.py, test_reply.py, kernel_object/test_history.py, test_recalled.py
   :S: ``-``

``clockwork.py`` [T]
   :F: 拨得动的两只钟：让电脑睡一觉、有人校时，都不用真的等（:ref:`时刻用墙上的钟，时长不算睡着的那一段`）。
   :A: ``-``
   :R: → clocks.py
   :R: ← test_clocks.py, test_sleeps.py, test_asleep.py
   :S: ``-``

``doors.py`` [T]
   :F: 把一个 ASGI 应用挂在本机端口上。
   :A: ``-``
   :R: → ``-``
   :R: ← test_mcp.py, keepers.py
   :S: ``-``

``machines.py`` [T]
   :F: 扮演别的机器：在这台 WSL 上复现部署 loommux 的人会遇到的环境，不用另找一台。
   :A: ``-``
   :R: → ``-``
   :R: ← test_serving.py, test_process_tree_life.py
   :S: ``-``

``homes.py`` [M]
   :F: 放错了当场说：一条测试有没有住处，住对了没有，带来的辅助是不是第二份（:ref:`放错了当场说`）。
   :A: ``-``
   :R: → ``-``
   :R: ← test_homes.py
   :S: ``-``

## tests/support/kernel_coverage

``sitecustomize.py`` [T]
   :F: 测试起的 kernel 趁活着把覆盖数据写下：kernel 不一定走得到退出那一步，自己崩溃的、道别的期限到了被 SIGKILL 的，来不及写。
   :A: ``-``
   :R: → ``-``
   :R: ← ``-``
   :S: ``-``
