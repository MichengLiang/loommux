# 更新记录

照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的样子记，版本号照[语义化版本](https://semver.org/lang/zh-CN/)：
0.x 里小版本进一位就可能不兼容。0.4.0 及以前（重写之前的实现）的记录在标签 `v0.4.0` 的
[CHANGELOG.md](https://github.com/MichengLiang/loommux/blob/v0.4.0/CHANGELOG.md)。

## [Unreleased]

## [0.16.0] - 2026-12-29

### 升级提示

- **对象协议不兼容**：直接读取 kernel 对象的客户端，请把 `notices`、`mailbox` 和 `history` 中 `notices` 的每一项从字符串改按 `{number, text, wakes}` 读取。只要文字就取 `text`。`Wakeup.notices` 仍是这一页显示的文字列表。
- kernel 对象新增 `heard`（已读到的最大消息编号）。调用 `left` 或 `delivered` 时，`heard` 请传这一页实际显示的最大消息编号，没有显示消息就传 `0`。`Cell.unread` 改为布尔值 `owed`，表示是否还欠使用者一页结果。
- 如果客户端按等待结束原因分支，请处理新值 `called`：先读消息，再用 `wait` 接着等，不要重复提交格子。

### 变了

- 等着时有话到了，也先回来：在 `cell`、`wait` 里等着一台 kernel，那台上来了信（`Kernels.post`、`loommux … post`）或环境的话，这次等待就先结束，话在那一页末尾，
  第一行写 `还在跑 · 有话到了 · 接着等用 wait`。格子与监视照跑，接着 `wait` 就接上。它是两个预估之外的第三个条件，默认就有，不用写；`Wakeup.reason`、
  响应头 `Loommux-Reason` 与日志的 `outcome` 多了一个值 `called`。话到以后再给等的事一秒：一秒里做完的，连结果带话在同一页，照旧是 `reached`。看一眼不因它
  回来（[loommux#067](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/067-words-do-not-end-a-wait.rst)）。
- 环境的话每一句只画一次：读过的，同一格再醒来不再重复。没读过的，哪一页都画：`wait` 点名监视的那一页上从此也有（原来没有，信要等到下一格），
  还在信箱里的也不用等到下一格。看一眼的那一页上照旧没有，也不算读过。
- 没有人读过、又叫醒人的话，跟到下一格；原来等它的人不欠那一页时，话随那一格过去就没有了。
- 耗时不再算进电脑睡着的那一段：跑着时电脑休眠了 90 分钟的一格，醒来那一页、页面与日志写的都是它干活的 126.7 秒，原来写 5528.3 秒。还在跑的同样，睡醒以后系统的钟一对上就改过来。
  开始与结束的时刻照旧是墙上的时间，自动回收与“最后操作”也照旧按它
  （[loommux#069](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/069-asleep-counted-as-work.rst)）。
- 日志 `cell.finished`、`look.finished`、`watch.finished` 与 `*.request` 多了 `started`（几点开始）与 `asleep`（中间睡着的秒数，睡过才有）；`seconds` 从此是干活的时间。
  拿记录的时间减 `seconds` 倒推开始的，跨过睡眠时会推错：改读 `started`。电脑每睡一觉另记一条 `host.slept`。
- 睡醒以后才登记的监视，`elapsed` 推过睡着的那一段时，开始写它真正开始的时刻。

### 加了

- kernel 启动失败时，错误信息会指出守护者在哪一步失败、这一步花了多久。`kernel.launch_failed` 日志还会保留各阶段用时、进程状态和原始异常回溯，方便区分进程没能启动、Jupyter 尚未就绪和控制通道没有回答等情况。启动时限不变
  （[loommux#068](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/068-launch-times-out-without-saying-where.rst)）。
- kernel 对象的 `cell`、`glance`、每个监视，与 `history`、`contents` 交回的每一格，多了 `asleep`：从开始到结束（还在跑的到此刻）之间电脑睡着的秒数，没睡过是 0。
- `loommux.notify(…, wakes=False)`：这一句不叫醒正等着的人，在他的下一页上。`loommux.speaker` 交回的函数同样，每一句自己说：
  `say("epoch 3/10 …", wakes=False)`。不导入 loommux 的，在 notice 约定的 metadata 里写 `"wakes": false`。
- 一个说话者叫醒人的话与不叫的，上界各算各的：进度说超了换成报告，“loss 变成 NaN 了”那一句照样留着、照样叫。报告写明说超的是哪一种。

### 修了

- kernel 进程已经拉起、却在就绪前启动失败时，排除故障后可以直接重启这台 kernel。原先重启会复用已经关闭的 ZeroMQ 通信上下文，导致新进程也连不上。
- 使用 `process_tree` 时，系统校时不再让守护者认错同一个进程。原先电脑睡醒后，守护者可能漏收另起会话的后代，或在看板上把同一进程的 CPU 用量重复计算
  （[loommux#070](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/070-tree-forgets-members-after-sleep.rst)）。
- 经 MCP 等着的客户端断开（进程没了、会话关了），那次等待随之取消，同 HTTP 的路由。原来它一直等到自己醒来：跑完的那一格算作看过，他回来以后没有人告诉他。
- 页面：从列表走进一台、再后退，焦点不再掉到页面开头：走进去在标题，从哪个链接进去的，后退就回到它。屏幕窄、左边放不下列表时，按着回车用“前一格”一路看下去，焦点也不丢。
- 页面：守护者升级以后，还开着的旧页面取不到代码着色这类用到才取的部分时，自己重新载入；正在打字或开着对话框时不打断，等走到别处再换。
- 页面：同时开着两页、各改一项设置，两项都留下；原来后改的那一页会把先改的盖掉。
- 自己那一格早已结束、还在等它登记的监视时，槽位被别人的格子占了，又因闹钟先响醒来，那一页写成“不在这一生的历史里，取不回”；现在照样从历史里取回。
- 回收一台 kernel 时两遍都收不掉（边界一直报错），守护者不再漏掉连着它的一组 zmq 连接；会关事件循环的宿主里，它们原来还能把回收垃圾的线程一直堵着
  （[loommux#072](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/072-connections-left-after-failed-recycle.rst)）。

### 已知问题

- WSL 恢复运行后，系统时钟可能稍晚才校准。若启用了按闲置时间自动回收，守护者可能把这段时间内刚用过的 kernel 当成整夜无人使用而收掉。自动回收默认关闭
  （[loommux#071](https://github.com/MichengLiang/loommux/blob/main/docs/issues/071-recycled-right-after-waking.rst)）。

## [0.15.0] - 2026-12-23

### 变了

- 跟着作业的监视（`%3`），页上第一行的耗时从作业开始那一刻算，与下面结局行的 `耗时` 是同一个数；原来从交给监视算起，照它估下一次会估短。⏰ 下面只写最近一行
  输出，不再另写一个停在最近一次输出时的秒数（[loommux#062](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/062-watch-and-job-elapsed.rst)）。

### 加了

- `watches.start(…, elapsed=秒)`：跟着一件登记以前就在跑的事时，说它已经跑了几秒；页上、页面里与日志里的耗时从它开始那一刻算。

### 修了

- 一台 kernel 出错不再带倒守护者的两处：盘满时申请一台，是它没能启动，原因写在它身上；回收一台时出了错，它照样离开，别的 kernel 照常
  （[loommux#065](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/065-one-kernel-takes-the-keeper-down.rst)）。

## [0.14.0] - 2026-12-23

### 变了

- kernel 用的 loommux 固定在守护者启动的那一刻：守护者启动时留一份自己的代码，此后拉起与重启的 kernel 都从它起，跑着时改源码、升级 loommux 都到不了
  kernel。kernel 派生的进程照旧用它们自己环境里的。`daemon` 的 `code` 与页面设置的“关于”写着是哪一份
  （[loommux#061](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/061-kernel-code-drifts-from-keeper.rst)）。

- 重启、回收 kernel 与停守护者，先请 kernel 自己收尾，再强收：正在跑的那一格被中断，还在跑的监视被取消、`finally` 跑完，`atexit` 跑到，没 `close` 的文件
  写完，shellwork、kiteline、Puppeteer 收掉自己起的，没人管的子进程先收到 SIGTERM。平时多花 0.1 到 0.6 秒；不听劝的（吞掉中断的死循环、卡住的一眼、
  不结束的普通线程）至多多等 4 秒，照旧一个不剩（[loommux#063](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/063-end-a-life-without-a-farewell.rst)）。
- 停守护者就是把每一台都回收：正收尾到一半的那一台照样收完；这几秒里再申请 kernel 当场被拒（`KeeperLeavingError`），不交回一个没人拉起的号。再按一次
  Ctrl+C 才是催它快走：不等了，直接收掉。
- 回收一台，它组里的子 kernel 同时开始收，不再一层等一层。
- 还在启动的 kernel 可以当场回收，不必等它的开机文件跑完。
- 随包的 shellwork 跟到最新提交。`cancel()` 与 `timeout` 的期限归整组：不理 SIGTERM 的后代，到点一样强制结束，要它活过任务，就让任务自己结束，或让它
  `setsid`。没跑完就交还的那一行先说是哪个预估到了。

### 加了

- 随包的 shellwork：`shellwork.run(…, service=True, ready="Local:")`，启动日志里那一行一出现就交还，不必等满写下的秒数；起好以前就退出的，当场交还结局。
- `loommux daemon refresh-code`（`daemon` 的 `refresh_code()`）：只在 kernel 里跑的那一半代码变了时，不重启守护者就换上，此后拉起与重启的 kernel 用新的，正在跑的不动。
  守护者与 kernel 之间的约定也变了，或新的一份试开一台起不来，就拒绝，说出为什么，原来的照常用。

### 修了

- 页面：状态栏的“几台在跑”把监视在跑的也数进去，与清理闲置里的“在跑”是同一个意思；原来只数前台正在执行的，训练在监视里跑着也写 0 台。
- 随包的 shellwork：解释器退出时，碰到收不动的一组不再漏掉排在后面的；叫停以后输出还被逃出去的后代握着时，不再空转吃满一个核。

## [0.13.1] - 2026-12-22

### 变了

- 页面：浏览器的标签页写号与描述（`21 跑测试 · loommux`），开着几台时分得出；新建一台以后，焦点直接落在写一格的地方
  （[loommux#038](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/038-page-rough-edges.rst)）。
- 页面：不能运行时，按钮旁边说的是页面上的下一步（`先在“更多”里重启`、`跑完这一格才能运行下一格`），不再是给 Agent 的工具名。交给 Agent 的那几句不变。

### 修了

- 页面：手机宽度配最大的字号时，页头的号、进程退出以后的下一步与状态栏的两格不再被截掉。
- 页面：列格子、取旧的一格断在路上时说“没有收到回答”，不再说“不知道它执行了没有”。
- 守护者读一台 kernel 的消息出错、结束了它的这一生以后，`restart` 不再偶尔停在“正在重启”、约 30 秒后失败：上一生没读走的回答，不再被当成新的
  一生已经就绪（[loommux#060](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/060-restart-reads-stale-ready.rst)）。

## [0.13.0] - 2026-12-22

### 变了

- `wait` 的说明从什么时候用讲起：手上的事都做完了，要的东西只有等它跑完才有，才用它，单独交。它停住的是你，同一条消息里排在它前面的那几页也要等它
  醒来才读得到；还有事就先去做，后台的先结束了，结局以 📬 到下一页。原来第一段讲等哪一格，“主壳空着，等的时候还能回来交别的格子”会读成可以一边等
  一边做。想知道它走到哪，说明教看一眼，不再教写一个短的 `wait`。总说明与 `cell` 的说明跟上；`docs/how-to/mcp.rst` 添了一节“测试在跑，手上还有活”。
- **可能不兼容**：wheel 里随包的顶层包 `docparts` 换成了 `quire`（reST 的读者搬了家）。PyPI 上另有一个无关的 `quire`，装进同一个环境会互相覆盖，
  不要一起装。
- 随包的 Hypermorph 与 quire 跟到各自的最新提交；`anycorn` 从 0.20.2 起。

### 修了

- 说明（docstring）写成 CRLF 的，与 LF 的读得一样；`.. note::` 那一行接着写到下一行的，读成同一段，里面的引用不再断开
  （[loommux#058](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/058-vendored-rest-reader-behind.rst)）。

## [0.12.1] - 2026-12-19

### 修了

- 不点名的 `wait` 接得上刚结束的：作业或监视恰好在上一页与这次 `wait` 之间结束时，当场醒来、画出它的结局；原来交回上一页原样，还写着它在跑，
  结局到下一格才以 📬 送到（[loommux#055](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/055-bare-wait-after-job-just-ended.rst)）。
- 话多的作业没跑完就交还、输出换成“输出已省略”时，提示语之后附上最后 5 行：作业号、进度与“待处理”都看得到。
- 有 heredoc 的格子，`exec(In[n])` 能重跑，不再是 `NameError`
  （[loommux#047](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/047-heredoc-in-not-executable.rst)）。

## [0.12.0] - 2026-12-19

### 变了

- 两个预估写成一样，说的是这件活中途不出声：写了的 `longest_quiet` 不小于 `done_within` 时，这一次不因安静醒来，到点只说“过了预计的 N s”。
  原来两个同时到报 `quiet`，写成一样、一声不出的活醒来可能说“安静过了预计的 N s”。没写的两个默认（各 10 秒）照旧：同时到说“10 s 没有新输出”。
- 只写了 `done_within`、被没写的 10 秒安静叫回来时，那一页在“10 s 没有新输出”之后点出 `longest_quiet 没写`。
- `cell` 的说明讲两个预估各看什么（过了多久、有没有出声），`--longest-quiet` 按这件活出不出声分三种写：出声的写间隔，不出声的两个写成一样，
  说不准的先不写；`--longest-quiet` 的选项说明跟上。“不写时两个都是 10 秒，几秒内结束的格子不用写”挪到这一段开头。

## [0.11.0] - 2026-12-19

### 变了

- 说明里不再提旧名字：`cell`、`look`、`wait` 的说明去掉“写了旧名字 `timeout`、`silence`”那一行，`watches.start` 去掉“写了旧名字 `remind`”。
- 写了 `timeout` 时，`cell`、`look`、`wait` 与 HTTP 的三条路由说这里怎样写（“这里没有 timeout：写 done_within=，……”），不再说它改过名。
  `silence`、格子头的 `--wait`、`--silence` 与 `watches.start(…, remind=)` 照不认的名字拒收，不再单独说新写法；`Watch.remind()` 不在了。
- `cell` 的说明不再点名凑整的数（“不写 30、120、600 这类凑整的数”那半句删掉）：怎样估由“上一次的耗时加几秒或一成”与照实测写的例子来教。
- **不兼容**：到点醒来的原因从 `timeout` 改叫 `overdue`（过了 `done_within` 还没做完，那件事照常在做），`Wakeup.reason`、响应头
  `Loommux-Reason` 与日志的 `outcome` 一起变；`reached`、`ended`、`quiet` 不变。参数叫 `done_within`，原因却叫 `timeout`，一件事两个名字；
  `timeout` 在 shellwork、systemd 里说的又是任务被停掉。数 2026-12-19 以前的日志时，`outcome` 的两个值都认。

## [0.10.0] - 2026-12-19

### 变了

- 等待的数改名，说成对工作的预估（[loommux#054](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/054-alarms-written-as-insurance.rst)）：
  格子头 `--wait`、`--silence` 改为 `--done-within`（预计多少秒之内做完）、`--longest-quiet`（健康时两次输出之间最长安静多久）；`cell`、`look`、`wait`
  的参数（Python、MCP、路由的请求体）`timeout`、`silence` 改为 `done_within`、`longest_quiet`；`watches.start(…, remind=秒)` 改为
  `background=True, done_within=秒`，`Watch.remind(秒)` 改为 `Watch.background(done_within)`。旧名字不收，拒收时说出新的写法。`Wakeup` 的
  `timeout`、`silence` 改为 `done_within`、`longest_quiet`，多了 `written`（写的人说了哪几个）。日志 `cell.request`、`look.request`、
  `wait.request` 的字段随之改名，多了 `written`：写下的 10 秒与默认的 10 秒从此分得出。Hypermorph 的 `wait` 仍叫 `timeout`、`silence`。
- 不点名的 `wait`（不给 `until`）在主壳空着时，接着等上一页没有着落的监视：最近一格登记或交出去、还在跑的，加上亮着 ⏰ 的，任何一个结束就醒；
  这些都没有就等全部还在跑、不是服务的（[loommux#053](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/053-bare-wait-misses-pending.rst)）。
  以前主壳空着就当场醒，交回上一页，放到后台的作业一个也不等。替读的人挑了的那一页，再写一行还在跑、这一次没等的。`Wakeup` 多了 `picked`。
- 闹钟先响时，写了预估的写 `过了预计的 31 s`、`安静过了预计的 8 s`；没写、用默认的照旧 `等满 10 s`、`10 s 没有新输出`。
- 路由的请求体拒收不认的字段（以前静默丢掉，`{"timeout": 30}` 照默认的 10 秒等）；旧的 `timeout`、`silence` 拒收时说出新的写法。
  预估不是正的有限秒数时，`cell`、`look` 在交出去之前就拒，消息用新名字。

### 新增

- 交格子时把两个预估交进 kernel：`Kernel.submit` 多了 `done_within`、`longest_quiet`（没给时取格子头），记在 `Cell.expectation`，发
  execute_request 时写进 `metadata["application/vnd.workbench.expectation"]`（workbench 的第三条约定）。kernel 里在前台等命令的代码（shellwork
  的 `run()`）没写自己等多久时跟着它，结局或“待处理”那一行与格子落在同一页上（shellwork#004）。
- 页上对账：写了预估、这件事在这一次等待里做成了，实际又不到预估的三分之一、差出 10 秒以上时，第一行并排写 `预计 320 s · 估大了 12 倍`。
  等待开始前就结束的、出错结束的不对账。`Wakeup` 多了 `since`（这一次等待开始的那一刻）。
- `loommux.contract.estimates`：两个预估的默认、“参数、格子头、默认”的取法与旧名字的改名说法写在这一处，观察者与守护者共用。

## [0.9.1] - 2026-12-18

### 修好了

- 守护者按号给 kernel 发中断（`interrupt`）与强杀的那两处，也拒收小于等于 1 的号，与 0.9.0 里进程树的边界和守夜人一样：`os.kill(0, …)` 落在
  守护者自己整组，负数是一整组或所有人，1 是 init（守护者以 root 跑在容器里时，就是容器的 1 号进程）。正常使用碰不到，kernel 的号不会是它们；
  拒收只让一次失守在这里报错，不至于收掉别的进程。

## [0.9.0] - 2026-12-18

### 新增

- 没有 systemd 用户实例的 Linux（多数容器与云沙箱）也起得来：在 `.loommux/config.py` 里写 `boundary = "process_tree"`，每一生以进程组加
  以 kernel 为根的进程树为界，守夜人用 pidfd 等守护者、读 `/proc` 列进程（不要 `ps`），收的时候经核对过启动时刻的 pidfd 发信号，
  进程号在这之间换了主人也打不到别人。守得住的弱一档：用新会话逃出进程组、又马上过继走的
  进程（双重 fork）收不掉，看板上的内存比 scope 偏多。Docker 与 Kubernetes 默认的容器、系统容器这些还没有人走过的环境记在
  [loommux#049](https://github.com/MichengLiang/loommux/blob/main/docs/issues/adopted/049-untranslated-environments.rst)。
- 设置 `boundary`：每一生以什么为界，`None` 取这个操作系统的第一种（Linux 上是 `systemd_scope`，macOS 上是 `process_tree`）。`loommux.daemon`
  多了同名参数，`daemon` 对象多了字段 `boundary`，每一生的环境里多了 `LOOMMUX_BOUNDARY`，日志 `daemon.config` 多了字段 `boundary`。

### 变了

- `serve` 在绑端口之前核对两样，不成立就不启动。选的边界（没写时是 systemd 用户实例的 scope）在这台机器上开不起来，以 2 退出，stderr 上是
  `systemd-run` 的原话与还能选的边界；以前照常起来，要到拉起第一台 kernel 时它才以“没能启动”结束。解释器没有 `os.pidfd_open`（例如 uv 装的
  CPython 3.13.6），或者有它而系统调用不通（内核太旧、沙箱拦了 `pidfd_open` 或 `pidfd_send_signal`），以 1 退出，说出换哪个、放行什么；以前守护者在第一台 kernel 退出时崩在监督里。
  机器上根本没有 `systemd-run` 时同样以 2 退出，说“这台机器上没有 systemd-run”，不打回溯。
- kernel 自己退出以后，守护者只读它的退出码、不收尸：它在 `ps` 里以僵尸的样子留到这一生由重启或回收结束。进程号因此不会在这期间被别的进程
  用上，回收时不会把别人的进程组认成这一生的。
- heredoc 的收尾照旧只写名字；收尾那一行名字后面手滑带上的右括号也认，这一格执行完在那一页上说一句（交出去了还是丢掉了）。右括号归
  外面那句 Python：开头那一行自己还开着的圆括号由它从里往外合上（`f(<<A` … `A)`），碰到 `[`、`{` 就停，剩下的丢掉（`f(<<A)` … `A)`）。
  正文里单独一行的 `名字)` 从此就是收尾。

### 修好了

- wheel 带着的 shellwork 跟上它的 D-034（shellwork#003）：leader 已经结束、它的进程号又被别的进程拿去时，`Popen` 的 `kill`、`terminate`、
  `send_signal`，`Job` 的 `cancel` 与解释器退出时的清场什么都不发；以前会打到拿着这个号的那个进程的整个进程组。`wait()` 过的 `Popen`
  不再一直算作还在跑。

## [0.8.0] - 2026-12-17

### 变了

- 闹钟先响时，那一页第一行说是哪一个：到点写 `Out[4] · 10.0 s · 还在跑 · 等满 10 s · 接着等用 wait`，静默写
  `还在跑 · 35 s 没有新输出`（以前是 `还在跑，35 s 没有新输出`）；到点以前只写“还在跑”，与监视先结束、主壳还在跑的那一页分不出来。
  秒数是这一次的闹钟。排队的一格、没看完的一眼、还在跑的监视、kernel 还在启动或重启的那一行同样写上；等到了、kernel 被回收时不写。
  `Wakeup` 多了字段 `timeout`。
- kernel 里读这一生每一格输出的名字从 `Outputs` 改成 `Out`：`Out[n]` 是第 n 格看得见的全部输出（打印的、展示的、表达式的结果、
  回溯），`Out.raw(n)` 是原样的一串；`Out[n]` 作为最后一个表达式时照原文显示，放进列表、字典里照 repr 写。`Out` 是格子号到输出的映射：
  `n in Out`、`len(Out)`、`for n in Out`、`Out.get(n)` 照常。IPython 原来的 `Out` 是值缓存 `_oh` 的别名，值照旧在
  `_n`、`_oh` 与 `_`。`Outputs` 这个名字没有了。
- 醒来那一页上一格那一段的标题写 `Out[3] · 1.2 s:`（以前 `In [3]`），与取回它的写法相同；句子里说交进去的那一格照旧写 `In [3]`
  （“In [3] 还没跑完”“之后 In [4] 已交进来”“↩ In [12] 跑完了，你还没看过：输出在 Out[12]”）。
- MCP 的 `restart` 等新的一生启动好再交回（至多 60 秒），交回与 `use` 同一段：`重启了 1：描述（idle）。` 加开场白，号在 `_meta`；
  没能启动的当场说出状态与原因。`recycle` 等它连同组里的子 kernel 都结束，交回 `回收了 1（连同 1/1）`，回收的是会话的默认时接一句之后先
  `use`。以前两者按下就交回 `1 在重启`、`1 在回收`，要再 `wait` 一次才知道好了。命令行与 Python 句柄上的同名命令照旧按下就返回。
- wheel 带着的 shellwork 跟上它的 D-033：`shellwork.run` 等着时照 `subprocess.run` 把输出写出来（`capture_output=True` 只收着不写），
  `check=True` 不把还没跑完的当成功；`Job` 多了 `poll`、`terminate`、`send_signal`、`check_returncode`；同一格里已经写出的结局不再
  以 📬 送一次。

### 修好了

- 等的期间 kernel 被回收，那一页末尾的“kernel 已被回收”不再被名字里带“回收”两个字的监视吞掉。
- 等的期间 kernel 被回收，还没跑完的那一格不再写“接着等用 wait”：它不会再跑完，也没有可等的。
- 取消一个监视时它等的事恰好已经完成，监视不再以 `ok` 结束、下一页也不再以 📬 送出它的结局：请求过取消的，一律以 `cancelled` 结束，
  交回的值不显示、不记进 `result`
  （[loommux#048](https://github.com/MichengLiang/loommux/blob/main/docs/issues/closed/048-cancelled-watch-still-delivers.rst)）。

## [0.7.0] - 2026-12-15

### 变了

- 闹钟先响、那一格还占着主壳时，那一页第一行末尾写着下一步：`In [4] · 10.0 s · 还在跑 · 接着等用 wait`。忙时再交被拒的那句话也说：
  `In [4] 还没跑完，跑完才能交下一格：用 wait 等它，或用 look 看一眼`；格子写成页上的坐标，以前写票号 `cell-4`。
- MCP 的 `cell`、`look` 收结构化参数：`kernel`、`timeout`、`silence`、`full_output`，`cell` 还有 `watches`，与 `wait`、门上的路由同名。
  以前只收 `source`，说法只能写在第一行的格子头里；格子头照样认。
- 等多久、等谁，参数与格子头两处都写时以参数为准，参数没写的取格子头；以前整格拒收。MCP、门上的路由、命令行与 Python 的
  `loommux.cell`、`look` 都这样。`kernel` 两处指着不同的两台时仍然拒收。日志的拒收代码 `header_twice` 与
  `header.SaidTwiceError` 随之删去。
- 页面与检查器的页头只写标题，不再带英文名与一句说明；设置页的文案改短。
- 一页渲染出错时，只换下这一页，侧栏与别的页照常，换一页或点重试就回来；以前整个页面变白。
- “kernel 们”那一页改叫“Kernel”。
- 页面的内容靠左排，标题在每一页的同一个位置；设置页左侧多一列组名，点了跳到那一组。
- Kernel 那一页只剩一张表，一屏看完：一行一台，点一行的任何地方走进那一台；窄屏也放得下。以前每台的代码与输出都摊在表下面。
- 挑一批来收改叫“清理闲置”，在页头右边：写条件，当场列出合条件的各台，勾着的一起回收，逐台说收了没有。有过会话与没有会话的不再
  分成两张表。
- “Agent 视角”那一页没有了：看的部分是每一格输出上的“Agent 读到的”，写的部分是 Kernel 那一页最下面写一格的地方。原来在那里交一格并等、
  闹钟先响时接着等；要看“还在跑”那一页，用门上的 `/kernels/{kernel}/cell` 与 `/wait`，或者命令行。
- 页面：很长的输出不再分段，“前面还有多少行”“后面还有多少行”的按钮没有了，一直往下（往上）滚就是；Home 到第一行，End 到最后一行。
  选中的几行滚出去也不会断，跨几屏选取复制得全。
- 自动回收搬到设置页，自成一组；解释器、开机文件与地址在设置页的“关于”。
- 界面上写“会话连接中”“会话断开 12 分钟”，不再写“在场”“按住 2 处”；申请 kernel 的按钮叫“新建”，建好就到它那一页。
- 申请 kernel 时工作目录不存在、或不是目录，当场拒收（`loommux.NoDirectoryError`），不再开出一台起不来的；开头的 `~` 是家目录。
- 自动回收与筛选的分钟数至多一年（525,600）。
- `restart` 与 `use` 的说明写明什么时候用哪一个：想要一台干净的就重启；第一次用、原来那台已经不在了，才申请新的。
- `cell` 醒来时自己那一格已经被后来的格子覆盖：取回的那一页照它还在槽位上时画，写着耗时、出了什么错与环境的话，第一行末尾说之后
  交进来的是哪一格；以前只写“取自历史”，出错又太长时看不出它失败了。
- 总说明与 `cell`、`look`、`wait` 的说明写明：同一条消息里的调用一个接一个执行，全部回来才读得到，长格子后面跟一眼、`wait` 前后再交
  一格，都换不来并行；等着的时候还想做事，闹钟写短，回来做完再接着等。

### 新增

- wheel 带着 shellwork（起外部命令、等它、停它；说明里的 `shellwork.run(...)` 就是它），随 loommux 以 Apache-2.0 分发，元数据不因它多
  一条依赖。kernel 开机不自动导入它：要开机就有，在 `.loommux/startup/` 放一个开机文件写 `import shellwork` 与
  `%load_ext shellwork.ipython`（README 的“起步”）。
- 在一格里等别的 kernel（`loommux.cell`、`look`、`wait`），那台在动，这一格也算有动静：静默的闹钟重新计时，不再十秒就被叫回来；那台
  停住了，照样响。套几层都成立，页面上不多一个字。别的工具照 `application/vnd.workbench.activity` 这条约定也能这样说。
- 给另一台 kernel 前面的人写信：`await Kernels.post(8, "改完了")`，落在他的下一页末尾，写着寄信的是几号、在做什么。命令行是
  `loommux --caller 名字 kernel 8 post "…"`。
- 在场簿说得出此刻按住一台 kernel 的 MCP 会话各在本机上哪个进程里：`presence` 的 `hosts`。
- 闹钟先响、没有回来看就交了下一格时，下一格的那一页末尾说一声是哪一格、输出在哪里（`↩ In [12] 跑完了，你还没看过：输出在 Outputs[12]`），
  再接上它跑着时环境说的话与别人寄来的信里还没读到的。自己中断的那一格不提。
- 格子里能写 heredoc，手感同 Ruby：`<<名字` 就是一个普通的 `str`，正文从下一行起，到单独一行的同一个名字为止，引号与反斜杠都不用
  转义，正文从不展开。`<<名字` 所在的那一行是一句写完的 Python，该写一个值的地方都能写：`(here / "a.py").write_text(<<PY)`、
  `shellwork.run(<<BASH, cwd=here)`。每个 kernel 生来就有，不用加载。
- 日志的 `mcp.session.opened` 写着对面是哪家客户端、什么版本、说哪一版协议（`client`、`version`、`protocol`）；会说新协议的客户端
  先试的那一下记成 `mcp.protocol_tried`。
- 页面：一台 kernel 有了自己的一页，从列表点它的号进去。左边是这一生的格子，一格一行；右边是正在看的这一格，代码与输出对着看，
  各自滚动；最下面一直有写一格的地方，运行或看一眼。每一格的输出都能在“原文”与“Agent 读到的”之间切，历史里的也能。不点哪一格时
  跟着最新的走，点了就停在那里；看的是哪一格写在地址里，刷新、发给别人都回到同一格。工作目录、进程号、第几次拉起与 Python、IPython 的
  版本在页头的“更多”里。
- 页面：Kernel 列表的每一行能勾，勾几台一起回收；勾了父 kernel，它的孩子随它走。有人刚用过的不收，说出来，再按一次才收。
- 页面：最下面一条状态栏，哪一页都写着与守护者连上没有、几台在执行、这台机器还有多少内存。守护者停了，当场说连接断了。
- 页面：每一格、每个监视的输出能整份复制，看着“原文”还是“Agent 读到的”就复制哪一种。焦点在输出里时，全选只选这一块，复制拿到全文。
- 页面：搜索词与列表怎样排写在地址里，刷新、走进一台再回来都还在。
- `history` 交回的每一格带着状态、错误、起止时刻、要不要完整输出与环境的话；以前下一格一来，这几样就没了。
- kernel 对象的命令 `contents`（命令行 `loommux kernel KERNEL contents`）：这一生的格子一格一行，不带输出，代码只给第一行。
- 门上的 `GET /kernels/{kernel}/cells/{number}/page`：翻回去看一格结束时 Agent 读到的那一页，由同一个函数画，逐字相同；
  结束以后它起的线程又打印的，这里也有。

### 修好了

- 看板读一台 kernel 出错时只少它这一台，别的照常更新；以前看板的来源整个坏掉，之后的请求等满超时（0.6.0 的已知问题，loommux#031）。
  kernel 的 cgroup 在打开以后才被收走，也当作已经收走了。
- 中断落在 IPython 的输入转换里时，那一格不再多出几十行内部回溯，盖过真正的那句话（loommux#028）。
- 同一条日志在终端与 JSON 里写同一个毫秒；以前约两千条里有一条差一毫秒，落在一秒的末尾就差到下一秒。
- 自动回收写一个极大的分钟数，守护者不再崩掉、带走全部 kernel。
- 页面：翻到输出很长的一格不再顿一下，一格打印到几万行，页面也不越来越慢。以前 2,400 行的一格每次点开停 0.1 秒。
- 页面：跟着最新几行走时拉过窗口，不再偶尔跟丢。
- 格子里的 `input()` 当场报错；以前没有地方输入，那一格一直在跑，直到中断。
- 页面与检查器：侧栏收起（或展开）快要停稳时再点一下，不再弹回去。以前这一下等于没点。
- 看一眼不再改动格子的结果。以前看过一眼，`_` 就停在那时的值上不再更新，上一格（或正在跑的那一格）的 `Out[n]`、`_n` 还会变成
  那一眼的值。

### 已知问题

- 含 heredoc 的格子，`In[n]` 是转换以后的源码：`exec(In[n])` 报 NameError，回溯里印的是 `__MSG_1__` 这样的占位名
  （[loommux#047](https://github.com/MichengLiang/loommux/blob/main/docs/issues/047-heredoc-in-not-executable.rst)）。你交的原文在 `_iN`。

## [0.6.0] - 2026-12-12

kernel 改用号寻址，名字退成可改的描述。不兼容：按名字申请、按名字寻址的写法都要改。

### 变了

- 守护者按申请的先后给 kernel 发号：第一台是 `1`，第二台是 `2`，回收了的号不再发；守护者重启以后从 `1` 重新数。组里的孩子在父
  kernel 名下另起：`7` 的孩子是 `7/1`、`7/2`。格子头的 `--kernel`、MCP 工具的 `kernel`、命令行的 `KERNEL`、`Kernels.get` 都写号；
  格子头、MCP 工具、命令行与申请时的 `parent` 写的不是号时，当场说出号怎样写（`Kernels.get` 还要取 `daemon`、`board`，不核对写法，
  写错时是 `ObjectNotFoundError`）。
- 申请写描述（这台 kernel 在做什么，一行，必填），不再写名字：`daemon create(description, cwd, parent)` 交回发出的号，MCP 是
  `use(create=true, description="…")`，kernel 里是 `await Kernels.create("…")`。
- kernel 里 `Kernels.name` 改成 `Kernels.id`（这台的号）；环境变量 `LOOMMUX_KERNEL` 的值是号。
- MCP `use` 的参数改成 `kernel`、`create`、`description`、`cwd`、`parent`；开场白第一句是号与描述，例如“申请了 7：日志复盘（idle）”。
- 撞名与名字里带 `/` 的两种拒收（`NameTakenError`、`SlashInNameError`）没有了：号不由申请的人挑，描述可以重复。
- 日志里 `kernel=` 是号；文件出口的每一条带上 `daemon`（这一次守护进程起来的时刻），复盘按它与号分组。
- 看板 `select` 交回的每一项里 `name` 改叫 `kernel`；在场簿的 `heartbeat` 参数 `name` 改叫 `kernel`（命令行 `presence heartbeat --kernel`）。
- systemd 给每一生的 scope 描述从 `loommux <名字>` 改成 `loommux <号> · 守护者 <进程号>`：号只在一个守护者里唯一。
- MCP 客户端在会话开始时取工具表：升级、重启守护者以后，客户端重连一次（Claude Code 里 `/mcp` 选这个服务器重连），`use` 的新参数
  才出现；没重连时客户端手里还是旧的 `use(name=…)`，申请会以“申请要写这台 kernel 在做什么”被拒。

### 新增

- 改描述：kernel 对象的命令 `set_description`（命令行 `loommux kernel KERNEL set-description`），kernel 里 `await Kernels.set_description("…")`，
  MCP 里 `use(kernel="7", description="…")` 接上一台时顺带改它；日志记 `kernel.described`。
- MCP `use` 说的是一台 kernel 时，结果的 `_meta` 带 `{"loommux/kernel": "<号>"}`：驱动 MCP 的程序照它取号，不从开场白里抠。
- 看板与页面带着描述：表格与卡片上号在前、描述随后，查找同时认号与描述，号按数值逐节排。
- `interrupt`、`cell` 与监视的说明写清中断到哪里为止：信号只给 kernel 进程，格子起的子进程停不停看起它的一方。行为没有变。

### 修好了

- 监视的结局（📬）只送一次：同一格醒来几次时，后面几页不再重复同一封。
- 读的人没等到一格的最后一页就交了下一格时，上一格里监视的结局不再丢，随下一格送到。
- 点名了一个不是这一格登记的监视时，它的结局照旧送到，不再被当成已经画过。

## [0.5.0] - 2026-12-10

一次不兼容的重写：0.4 的同步 jupyter_client 桥与八个 MCP 工具不再有，换成一个按名字托管 kernel 的守护者，建在 Hypermorph 上。
从 0.4 升上来，照 [README](https://github.com/MichengLiang/loommux/blob/main/README.md) 的“起步”重新接上。

### 变了

- 守护者（`loommux serve`，或在 IPython 里交给 Hypermorph 的 Workbench 托管）按名字拉起、重启与回收 IPython kernel。kernel 是活对象：
  状态、命令与醒来的那一页，对 MCP、命令行、Python 句柄与页面是同一份。
- MCP 门在守护者的 `/mcp/`，工具是 `use`、`cell`、`look`、`wait`、`interrupt`、`restart`、`recycle`；会话记得默认的那一台，上下文压缩以后
  还在。
- 命令行是一位信使：每次调用一个请求，等待发生在守护者的门里，只有一个 Bash 的 Agent 照样能用。
- 设置写在配置目录 `.loommux/` 里（`config.py` 与开机文件的 `startup/`），`loommux init` 建一个带注释的。

### 新增

- 交一格并等，两个闹钟（最多等多久、多久没有新输出）；闹钟先响时那一格照常在跑，接着等。看一眼在子壳里执行，前台忙时也进得去。
- 监视：格子只启动，要一直跑下去的活儿登记成监视，主壳空出来接着用。`Outputs` 读回这一生每一格的输出。
- 子 kernel：kernel 里的 `Kernels` 开、等、回收自己的孩子，孩子随父 kernel 回收。
- 页面：看板（每个 kernel 在干什么、占多少内存与 CPU、最后一次被操作是什么时候）、在场与按规则自动回收；`/inspector` 是 Hypermorph 的检查器。
- 守夜人：守护者来不及收尾就消失时，每一生自己收掉。
- 守护者的日志一行一件事，默认另以 JSON 一行写进 `.loommux/logs/daemon.jsonl`。

### 平台

- Linux 是主场景：kernel 的每一生放进 systemd 用户实例的一个 scope（cgroup v2）。
- macOS 有完整的译本（边界是进程组加以 kernel 为根的进程树），在 GitHub 托管的 macOS 26 机器上跑 CI。
- Windows 留了口：拉起 kernel 时说还没有 Windows 的译本；眼下 `loommux serve` 在 Windows 上起来就停，卡在上游 Hypermorph 的信号处理。

### 分发

- wheel 带着 Hypermorph、docparts 的三个模块与圈点的运行时副本（顶层的 `hypermorph`、`docparts`、`quandian`），元数据里只写第三方依赖；
  副本随 loommux 以 Apache-2.0 分发。PyPI 上另有一个无关的 `hypermorph` 包，别与 loommux 装进同一个环境。

### 已知问题

- 平台读看板时抛出没接住的异常，看板的来源就坏了，之后的请求等满超时
  （[loommux#031](https://github.com/MichengLiang/loommux/blob/main/docs/issues/031-board-reading-bulkhead.rst)）；Linux 上没撞上，macOS 上撞上的可能小。

[Unreleased]: https://github.com/MichengLiang/loommux/compare/v0.16.0...HEAD
[0.16.0]: https://github.com/MichengLiang/loommux/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/MichengLiang/loommux/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/MichengLiang/loommux/compare/v0.13.1...v0.14.0
[0.13.1]: https://github.com/MichengLiang/loommux/compare/v0.13.0...v0.13.1
[0.13.0]: https://github.com/MichengLiang/loommux/compare/v0.12.1...v0.13.0
[0.12.1]: https://github.com/MichengLiang/loommux/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/MichengLiang/loommux/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/MichengLiang/loommux/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/MichengLiang/loommux/compare/v0.9.1...v0.10.0
[0.9.1]: https://github.com/MichengLiang/loommux/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/MichengLiang/loommux/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/MichengLiang/loommux/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/MichengLiang/loommux/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/MichengLiang/loommux/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/MichengLiang/loommux/compare/v0.4.0...v0.5.0
