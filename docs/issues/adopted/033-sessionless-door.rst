# 033 门不再借 Mcp-Session-Id：宿主由守护者自己认出、自己看存活，默认与按住都不靠协议的会话

:发现: 2026-12-12，小汤，读 postcard 时与小亮讨论会话 ID 在门上承担的职责
:代码版本: ``6d9642d``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 愿望
:影响: 门的默认、按住与日志关联都挂在协议的会话上；迁到 MCP 2026-07-28 时一起失去着落，运维看不到宿主是否还在

## 处境

MCP 2026-07-28 版协议（SEP-2575）去掉了握手与会话：没有 ``initialize``、``Mcp-Session-Id`` 与 ``GET`` 长流。本机的 Claude Code
2.1.341 已经原生说这一版；工作区的 postcard（``playground2/postcard``）是只说这一版的服务器与客户端。loommux 的门今天建在 FastMCP 3
（mcp 1.x）上，Claude Code 是退回旧协议与它说话的。

门借 ``Mcp-Session-Id`` 做了七件事（:ref:`MCP 那扇门：管自己的 kernel，会话记得默认` 的“会话记得默认”“按住”，:ref:`看板与回收：最后操作、在场与组` 的“在场”）：
默认 kernel；``use()`` 不写参数时说出“我在哪”；看会话的 ``GET`` 流替它按住默认那台（给运维的“宿主还在”）；照 SDK 的 30 分钟忘掉
会话；日志里凭它串起一个会话；“设为默认才算在用、看一眼不算”；``use()`` 只说这个会话自己。协议一换，这七件一起没了着落。

## 想要的

门不依赖协议的会话。运维看一台 kernel 要不要回收，要的是两个信号：**发起它的宿主（Claude Code 这类 Agent 进程）还活着吗**，
与**宿主里的模型最后一次动它是什么时候**。前者是操作系统的事实，守护者自己读，像看板读 cgroup；后者已经是 kernel 对象上的
``touched``。宿主只是重启一下、换一换、等一等，回来接着用，也看得出来。

## 已知（spikes/01-sessionless-door/REPORT.md，2026-12-12 实测，探针可重跑）

* Claude Code 在新协议下的请求头与 ``_meta`` 里，没有任何能认出会话或进程的东西（E1）。
* 守护者凭 ASGI ``scope["client"]`` 的对端端口，4–6 ms 反查出本机上连进来的进程（pid、启动时间、命令行），进程死了立刻看得出；
  事后轮询抓不到一次性的客户端（20 轮抓到 4 次），只能在请求进来时认（E2）。
* Bash 里的命令行请求，祖先链上第一个已经以 MCP 身份连过的进程就是宿主；kernel 发来的请求走到守护者自己，按那台 kernel 的宿主
  递归；subagent 与主 Agent 是同一个进程（E3）。
* Claude Code 钩子的 ``session_id``、``agent_id``，经 ``tool_use_id``（与 MCP ``_meta`` 的 ``claudecode/toolUseId`` 同一个值）对得到
  每一次 MCP 调用；``http`` 钩子由 Claude Code 进程自己发出（E4）。
* SIGKILL 时 ``SessionEnd`` 钩子不来，进程表照样看得见（E5）。

七件事逐条的等价物在报告的“七件事，各自的等价物”。

## 要小亮定的

* 默认的钥匙用哪一层：宿主进程（零配置，行为与今天一样）；Claude Code 的 ``session_id`` + ``agent_id``（配一个钩子，重启后默认
  还在、subagent 各有各的默认）；或者不要默认、每次写号。
* 在场簿那个谁都能踩的按钮（``heartbeat``、``POST /kernels/{kernel}/attend``、``loommux attend``）留不留：宿主存活由守护者自己看以后，
  它只剩给不在本机的客户端。

## 修复要守住的

* 七件事的目的都还在：没写号时交给谁、压缩以后问得到自己在哪、运维看得到宿主在不在与离开多久、门里记的东西不堆着、日志串得起
  一个宿主的事、看一眼不算用、``use()`` 只说自己。
* 回收的正确性仍只看最后操作（``seen``）；宿主存活是给运维的信号。
* 认不出宿主的（不在本机、隔着代理、别的用户的进程）照“认不出”判，不当成“走了”。
* 与 MCP 是哪一版无关：先在今天的旧协议门上换掉会话，迁到无会话的门（postcard）时这一层不再动。

## 采纳

:采纳: 2026-12-14，小汤，照小亮的决定

要做，与 Hypermorph 那边的 MCP 一起排期、一起改。小亮（2026-12-14）定的原则：MCP 是底下的实现，它怎么变，loommux 自己的语义都不变。
实现还没开始；动手时设计写进 ``docs/explanation/mcp.rst``（“会话记得默认”“按住”）与 ``docs/explanation/recycling.rst``（“在场”）。

**联动的现状。**2026-12-14 核对：loommux 的门（``src/loommux/door/mcp/``）与 Hypermorph 的投影（它的 ``src/hypermorph/mcp.py``）都建在
FastMCP 3 上，锁 ``fastmcp>=3.4.13,<4``；postcard 还没有项目在用，只有 ``spikes/01-sessionless-door`` 的探针导入它。Hypermorph#166 写的去处是
FastMCP 4。loommux 的门不经 Hypermorph 的投影，两边各自用 FastMCP，共用的是工作台那一份锁，所以换实现要一起换。落在哪一个实现上，
两边一起定；这份记录要做的不取决于它。

**默认的钥匙**（“要小亮定的”第一条）由那条原则推出：一个会话一个默认，照旧。正文写“宿主进程（零配置，行为与今天一样）”，对 Claude Code
成立，对 dsh 不成立：``playground/dsh/patches/mcp.yml`` 配的是 ``connectionScope: agent``，一个 dsh 进程里每个 Agent 各开一个 MCP 会话、
各有默认。只按进程认，几个 Agent 就共用一个默认，一个的格子会交进另一个的命名空间。所以钥匙是宿主进程，加上客户端自己带的一个标记
（请求头，可以不带）：

* 不带标记的，一个进程一个默认。Claude Code 不用配置；subagent 与主 Agent 共用默认，与今天一样。
* dsh 由 ``playground/dsh/plugins/mcp-connections`` 给每个 Agent 的连接带上各自的标记；它的客户端的 ``headers`` 配置收额外的请求头
  （读 ``dsh-mcp-client`` 0.2.1-rc.5 的说明，没有实跑）。
* Claude Code 的 ``session_id`` 加钩子，换来的是“重启以后默认还在”，那是新的语义，不在这一份里。

**在场的按钮**（第二条）留着：``loommux attend``、``POST /kernels/{kernel}/attend`` 与 ``heartbeat`` 是 loommux 自己的语义，不因为底下换了协议而拿掉。
守护者自己看宿主存活，替下的只是 MCP 门凭 ``GET`` 流的那一种按住。

**另外要守住的**：同一个进程里带不同标记的两个客户端，默认互不相干；写成测试。

**已经先做的一步。**2026-12-14：开流时凭对端地址认出宿主进程（``keeper/hosts.py``），按住时记进在场簿的 ``hosts``。做它是为了寄信以外的那条路，
把话说进某一台前面的 Claude Code 会话，不等协议换版。默认的钥匙、按住与忘掉会话仍照 ``Mcp-Session-Id``，这份记录要做的都还没做；做的时候认人
这一步现成，存活改由进程表看，``hosts`` 的意思不变。
