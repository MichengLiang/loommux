# 019 切换的后半：叠回 loommux 的仓库，旧实现归档，改名，工作区里的用户迁过来

:发现: 2026-12-03，小汤，切换 workbench 的守护者时
:代码版本: ``a0e9a9c``
:性质: 愿望
:影响: 老 loommux 不再每天起；工作区里照它的名字与控制模型说话的工具、提示词与记忆在改名与迁移之前对不上

## 现在在哪里

2026-12-03 起，workbench 每天的 IPython 守护者是 kernel-wait：根上的 ``just loommux`` 起 ``kernel-wait serve``，听 8811，配置在
workbench 的 ``.loommux/config.py``（workbench ``971f0e8a``；配置目录的设计见 :doc:`/explanation/config`）。Claude Code 的 ``.mcp.json`` 与
DSH 的 ``patches/mcp.yml`` 都连 ``http://127.0.0.1:8811/mcp/``。老 loommux（``projects/loommux``，8801）不再由 ``just`` 起，但它的包还在
共享的 ``.venv`` 里，工作区里还有一批东西照它的名字与控制模型说话。

kernel-wait 是 loommux 自己的重构，不是接替它的另一个项目。2026-10-26 老 loommux 冻结功能、写下 ``docs/rebuild-brief.md``：用 AnyIO、
jupyter_client 的异步 API 与 Hypermorph 的活对象重写。为了写起来顺手，重构没有叠在原仓库上，而是在 ``poc/kernel-wait`` 另开了一处
（2026-11-13 起，2026-11-24 有了自己的仓库）。写完了就叠回去，叠回去以后它就是 loommux。

## 怎样叠回（2026-12-07 定，2–4 彩排过）

老实现的源码、测试与文档一样都不带过来：新的这边要的，已经消化进来，或者叠回以后自己写；其余的进历史，或者进归档。

1. 归档：``projects/loommux`` 的 ``0bda9ae``（老实现的最后一个提交）的树导出到 ``projects/loommux-archive/``，不带 ``.git``、不进 uv
   工作区，写一份 ``ARCHIVED.md``（照 ``projects/aktant-archive``），由外层 workbench 仓库跟踪。老仓库里被忽略、没进过历史的 ``tmp/``
   （issue002、hang-repro、stress 的复现与 dist-archive-2026-10-22）随归档带走，或者删掉。
2. 清场：在 ``projects/loommux`` 的仓库里，``0bda9ae`` 之上一个提交删掉全部文件，正文指向归档与这份记录。
3. 嫁接：把 kernel-wait 仓库的 ``main`` 取进去，根提交 ``2fc26c2`` 的父提交设成清场那一个（``git replace --graft``），``git filter-repo``
   固化。本机的 filter-repo（``ed61b40``）不认 ``--proceed``，给一个原样返回的 ``--message-callback`` 代替。
4. 哈希：提交日志里的由 filter-repo 自动改；文件里的照 ``.git/filter-repo/commit-map`` 改：kernel-wait 自己 24 个文件 44 处（多是问题
   记录的 ``代码版本``），工作区别处 7 处（Hypermorph#136、Hypermorph#151、Hypermorph#153、docparts#039、
   ``projects/dsh-toolviews/docs/ipython-tool-views.md``、``projects/shellwork/docs/shellwork-design-decisions.adoc``、
   ``.claude/scripts/ipython-cell-view/README.md``），各在自己的仓库提交。改完以后删掉 filter-repo 留下的 ``refs/replace/``。
5. 推送：叠好的 ``main`` 是 ``origin/main`` 的快进（老 ``main`` 本来就领先远端 6 个提交），不用 force。远端两条 dependabot 分支关掉；
   老仓库 ``tmp/release-verification-clean`` 那个 worktree 已经失效，``git worktree prune``。远端与 PyPI 照旧更新：发版要的 LICENSE、
   README、CI 与发布流程、CHANGELOG 由新的这边自己写，老实现的那几份随归档走。
6. 工作在 ``projects/loommux`` 接着做。``poc/kernel-wait`` 原地留着，连同它在共享环境里的安装：正在跑的守护者是从它起的进程，
   要它的文件直到这一生自然结束（下一次电脑重启）。改名以后它叫 ``kernel-wait``、这里叫 ``loommux``，不再同名，留作成员也不挡谁。
   守护者换代以后，根 ``pyproject.toml`` 去掉成员 ``poc/kernel-wait`` 与依赖 ``kernel-wait``，``uv sync --all-packages``，删掉目录。
   这一步 2026-12-12 做完：8811 上的守护者已经是 ``loommux serve``，登记去掉、目录删掉。删之前核对过，``94c9b07`` 可达的 251 个提交里
   248 个在这里有同一时刻、同一标题、树相同的提交；其余三个是冻结前后的维护，两个在这里另有对应的提交（``e25f5c3``、``3b9edbc``），
   一个只改 README 的冻结说明。
7. 改名：见“名字”。
8. 迁移用户，每个项目各自提交：见“还连着老 loommux 的地方”。不跟正在跑的守护者说话的（自己起临时服务的测试、对 8801 的
   ``LeaseAwareClient`` 用法、哈希与地址）改名以后就迁；跟守护者一起换代的（kernel 里的体征、shellwork 的交接、开机文件、提示词与
   阅读文档教的写法）等新名字的守护者起来以后迁：先迁，它们在老守护者起的 kernel 里就对不上名字。
9. 验收：一个隔离的 Claude Code 会话加 hora 走一遍：开桌、派伙伴、看体征。

彩排（2026-12-07，在老仓库的一份克隆上走 2–4）：一条直线 521 个提交；老实现的 275 个哈希与 19 个标签不变（``v0.4.0`` 仍是
``3134b3e``）；kernel-wait 的 245 个提交换了哈希，``main`` 的树与原仓库逐字节相同；提交日志里引用 kernel-wait 提交的 99 处
（在 76 个提交里）全部自动换成了新哈希。

## 名字

``kernel-wait`` 是这一处工位的代号，不是哪样东西的意思。改名不是把字面上的 ``kernel_wait`` 换成 ``loommux`` 了事，也不是哪里没顾上
就留着：每个名字照它说的意思起。绝大多数出现是包前缀（``kernel_wait.cell``、``kernel_wait.wait``……），说的是“这个产品”，换成
``loommux``。要逐个照意思看的，是代号进了协议与环境的地方：

* 环境变量 ``KERNEL_WAIT_URL``、``KERNEL_WAIT_NAME``、``KERNEL_WAIT_LOG``、``KERNEL_WAIT_LOG_LEVEL``、``KERNEL_WAIT_LOG_FD``；
* 门交回那一页的头 ``X-Kernel-Wait-Slot``、``X-Kernel-Wait-Ticket``、``X-Kernel-Wait-Reason``；
* 旁路消息的 MIME ``application/vnd.kernel-wait+json``，监视的父消息类型 ``kernel_wait_watch``；
* 日志的 ContextVar（``kernel_wait_kernel``、``kernel_wait_launch``、``kernel_wait_door``）、临时目录前缀、页面工程的包名
  ``kernel-wait-web`` 与图标、``.quire/config.toml`` 的命名空间；
* 工作区里：体征的 ``KernelWaitHome`` 与 ``source: Literal["loommux", "kernel-wait"]``，老的一支删掉以后这个区分就不在了。

意思本来就是“等一个 kernel”的，照意思这么叫，例如 ``tests/test_waiting.py`` 的
``test_wait_on_a_kernel_waits_for_the_cell_on_the_main_shell``。``application/vnd.workbench.notice`` 是工作区的约定，不带产品名，不动。
起名之前照工作区的规矩读《一隅三反录》与《设位录》。

设计文档里说“loommux 的……”、指老实现的地方（``docs/explanation/`` 里几十处，例如 :doc:`/explanation/mcp` 说的“loommux 的八个工具”、
:doc:`/explanation/recycling` 说的“loommux 的租约”），改名以后会读成在说自己：改成指向归档或老实现的提交。引用老实现提交的
（:doc:`/explanation/guidance` 的 ``941d81d``、``834a015`` 等）叠回以后就在同一段历史里，照旧有效。

## 问题簿

叠回以后只有一本问题簿，就是这一本：地址按 ``pyproject.toml`` 的项目名解析，改名以后 ``kernel-wait#019`` 就是 ``loommux#019``，
编号不动。老实现的问题记录（001–004）随文档进归档，它们说的事新的这边已经消化或另有去处：003（Hypermorph 删掉了
``runtime_owner="application"``）是这里的 :ref:`守护者是一个宿主持有的应用`；004（忙时拒收的格子呈现成正在跑的那一格）是这里的
忙时拒收；001（Windows 上的嵌套作业对象）随 Windows 适配看。

指着老记录的地址，改名以后会悄悄解析到这一本里同号的另一份，所以改成指向归档里的文件：``.aktant/hora/docs/explanation/buddies.rst:35``
与 ``.aktant/hora/docs/explanation/reading-recipes.rst:18`` 的 ``loommux#004``，
``playground/Hypermorph/docs/issues/closed/021-lifespan-runtime-owner-unused.rst:55`` 的 ``loommux#003``。

指着这一本的 ``kernel-wait#`` 改成 ``loommux#``：Hypermorph#151、Hypermorph#153（写在头字段 ``相关`` 里，检查查它：不改，改名以后
Hypermorph 的检查报地址找不到）、docparts#039、``projects/shellwork/docs/shellwork-design-decisions.adoc``、记忆
``project_loommux_connection_lease``。``projects/docparts/tests/test_front_end.py:197`` 的 ``Kernel-Wait#004`` 是测地址大小写的数据，
不是引用。

## Windows

主场景在 Linux。Windows 适配照“有等价的就保留，没有的就不要”。Linux 专属的在 ``keeper/process.py``（``systemd-run`` 与 cgroup）、
``in_kernel/lifeline.py``（守夜人）、``keeper/readings.py`` 与 ``keeper/board.py``（看板读 ``/proc`` 与 cgroup），进程退出靠 pidfd。

* 有等价的：Job Object 加 ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``，一生一个容器，守护者消失时带走整组（老实现
  ``src/loommux/kernel/runtime.py:52`` 写过）；等进程句柄代替 pidfd。
* 没有等价的：中断只打前台那一格。老实现在 Windows 上换掉整台 kernel（``src/loommux/session.py:283``），那是另一件事，不提供。

这是叠回以后的另一件工作，开它自己的记录。

## 还连着老 loommux 的地方（2026-12-07 重扫）

用到的都是公开面，没有谁用老实现的核心模块；aktant 与 ipyagent 的 ``src/`` 里没有一处 ``import loommux``。

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - 公开面
     - 谁在用
     - 迁到
   * - ``loommux.client.LeaseAwareClient``：取租约策略、写三个请求头、heartbeat 时定时 ping，其余就是 fastmcp 的 ``Client``
     - ``.aktant/runtime.py``、``.aktant/runtime-c.py``、``.aktant/runtime-d.py``、``playground/inputitem/examples/aktant_runtime.py``、
       ipyagent 的 ``tests/test_dialogue_kernels.py``、agora 的测试与 ``docs/explanation/engine-ipyagent.rst``、Hypermorph 的
       ``examples/kernel_desk``
     - 这里没有租约，没有等价物：普通的 fastmcp ``Client``，要自己的 kernel 就先 ``use(create=true)``
   * - kernel 里的 ``loommux`` 对象：``notify``、``recycle``、``rename``、``self``、``kernels()``
     - ``.aktant/notifications/upstream.py``、体征的提示语（``.aktant/vitals_ipython/_vitals_impl.py:465``、``:1114``）、agora 的
       ``docs/explanation/buddies.rst``、hora 的阅读文档、``.claude/skills/3d-modeling-craft/SKILL.md:106``
     - ``notify`` 有；``recycle``、``kernels()`` 走 ``Kernels`` 与句柄；``self`` 是 ``Kernels.id`` 与 ``Kernels.get(Kernels.id)``；
       ``rename`` 由号与描述取代（loommux#022 已关）：``Kernels.set_description``。体征那条“主 kernel 还没有名字，离开后不会保留”的提示服务的是
       老实现的保留规则（只留有名字的主 kernel），这里每个 kernel 在 ``create`` 时就有号与描述，提示随老的一支删掉
   * - kernel 里的 HTTP 客户端 ``loommux.daemon``：``Daemon``、``DaemonError``、``Kernel``
     - 体征（``.aktant/vitals_ipython/api.py:178``、``_vitals_impl.py:369``）、Hypermorph 的 ``examples/kernel_desk``
     - 体征已经有 ``KernelWaitHome`` 一支，删掉老的一支
   * - MCP 工具 ``run_cell``（参数 ``freeform``）
     - ``.aktant/loommux_ipython.py``、agora 的 ``tests/test_claude_code.py``、``examples/kernel_desk``、ipyagent 的测试
     - ``cell``（参数 ``source``）
   * - 内部模块：``identity``、``cell_header``、``config``、``mcp.factory``、``resource.settings``，与 ``python -m loommux.mcp.server``
     - 只有 Hypermorph ``kernel_desk`` 的测试夹具与 ipyagent 的一个测试，为了起临时服务
     - ``serve --config <临时目录>/.loommux``，本项目浏览器测试的起法

接线与文字：``.aktant/config.py:19`` 与 ``.claude/.mcp.json:9`` 还指着 8801（根上的 ``.mcp.json`` 已经是 8811）；
``.claude/settings.json5`` 讲 ``run_cell`` 的注释；两份 ``.claude/default-prompt/*/03-tools.md``；hora 的阅读文档（``--attach``、
``loommux.kernels()``）与 ``.aktant/hora/src/hora_buddies/prompts.py``；workbench 的《关于Ipython工具的思考与践行》；记忆。

依赖：Hypermorph 的 extra ``kernel-desk`` 与 test 组、agora 与 ipyagent 的 test 组依赖的是老实现的 ``LeaseAwareClient``，跟着上表迁。

已经照 ``kernel_wait`` 说话的，改名时再迁一次：体征、shellwork（``src/shellwork/ipython.py``、``src/shellwork/_runtime/handoff.py``、
``src/shellwork/_runtime/foreground.py`` 与文档）、DSH 的 ``ipython-frontend/src/dsh_ipython/crew.py``、根 ``justfile``、
``.claude/scripts/ipython-cell-view``。

## 修复要守住的

* 改名以后，workbench 的 ``.loommux/config.py``、``.mcp.json``、DSH 不用再动：端口、路径、服务器名、格子头与配置目录的名字今天都已是
  最终的；``just loommux`` 只换它调的那条命令。
* 配置文件里的日志在 ``.loommux/logs/daemon.jsonl``，文件名不带产品名，改名不动它。
* 老实现的 275 个提交与 19 个标签，哈希一个不变；推送是快进。
* 叠回以后，问题记录的 ``代码版本``、``复测`` 与解决一节的 ``提交`` 都认得出（``docparts check`` 的 issues 一步）；工作区里没有一处
  7 位以上的十六进制串还指着 kernel-wait 仓库旧的提交（照 commit-map 扫）。
* 没有一处 ``loommux#`` 的地址悄悄指错：指老记录的都指向归档。
* 正在跑的守护者不为这件事重启：改名不改行为，它要的 ``poc/kernel-wait`` 与 ``kernel_wait`` 一直在，直到它自然结束。
* 跟守护者一起换代的用户与守护者同时换：老守护者起的 kernel 里照旧名字说话，新守护者起的 kernel 里照新名字说话。

## 小亮定下的（2026-12-07）

* 这是 loommux 自己的重构，叠回去；不是两个项目之间的取舍。
* 归档照 aktant：老实现最后一个提交的树放进新目录，不另立仓库；原仓库与远端接着用。
* 老实现的源码、测试与文档一样不保留：要么已经消化进新的这边，要么进历史、进归档。
* 两段历史接成一段，提交日志与文件里引用到的哈希改成新的，为的是考古与溯源。
* 名字照意思起：意思是“等一个 kernel”的可以这么叫，代号不因为已经在那里就留着。
* Windows：有等价的就保留，没有的就不要；主场景是 Linux。
* 用户不用先问“还用不用”：它们用到的是公开面，照上表迁。
* 老实现有、这里还没有的功能（例如给 kernel 改名）是一项普通功能，排期在后，不挡叠回：loommux#022。
* 不安排重启：改名不改行为，正在跑的守护者照常服务，下一次电脑重启时自然换成新名字。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/019-loommux-takeover.rst``）

九步都做完，``kernel-wait`` 从此只在历史里。

第 9 步的验收没有另起一个隔离的会话：守护者 2026-12-08 换代以后，每天的活就在它上面做，比走一遍更长、更杂。

* 开桌、交格、看一眼、等、监视、shellwork 作业：12-08 到 12-11 它跑完 14760 格（``.loommux/logs/daemon.jsonl.*`` 里的
  ``cell.finished``），几张 hora 桌面在上面开着做完。
* 派伙伴：12-08 在真守护者上实测，派出的内置 Agent 在小汤名下的子 kernel 里照那一句交格，取信时回收（workbench ``5454687a``）。
* 看体征：每一页末尾的体征行就是它在 kernel 里说的话（workbench ``60b71717``）。

Windows 一节另开的记录是 loommux#029，已关闭。
