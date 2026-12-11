# Spike 01：没有 `Mcp-Session-Id` 以后，门靠什么认人

2026-12-12，小汤。Claude Code 2.1.341，vidaimock 0.3.1，postcard `af79502`，loommux `6d9642d`，WSL2（Ubuntu 24.04），Python 3.13.16。

## 为什么做

MCP 2026-07-28 版协议（SEP-2575）去掉了握手与会话：没有 `initialize`，没有 `Mcp-Session-Id`，没有 `GET` 长流。本机的 Claude Code
已经原生说这一版（E1）；工作区的 postcard（`playground2/postcard`）是只说这一版的服务器与客户端，有一天 loommux 的门可能落在它上面。

loommux 的门今天借 `Mcp-Session-Id` 做了七件事（`src/loommux/door/mcp/sessions.py`、`tools.py`，设计在 `docs/explanation/mcp.rst`
“会话记得默认”“按住”与 `docs/explanation/recycling.rst`“在场：有人一直踩，就别收”）。这个 spike 回答：会话 ID 没了，这七件事
的目的还能不能用别的办法达到，靠的是什么事实。

只做观察，不改 loommux 的代码。

## 跑法

在 workbench 根：

```sh
# E1、E3、E4、E5：真的 Claude Code（vidaimock 扮模型，不花额度）连探针服务器；五个情形，约 40 秒
uv run --package postcard-server python projects/loommux/spikes/01-sessionless-door/probe_host.py [mcp bash subagent kill9 term]

# E2：凭对端端口反查进程；轮询抓不抓得到一次性的客户端；此刻连着守护者的宿主（只读）
uv run python projects/loommux/spikes/01-sessionless-door/probe_peer_lookup.py [--daemon-port 8811] [--rounds 20]
```

`harness.py` 是两者共用的：探针服务器（postcard 的 MCP 端点 `/mcp`，外加收钩子的 `/hook` 与收 curl 的 `/bash`；每个请求进来时凭
`scope["client"]` 的对端端口认出本机上的进程与祖先链）、vidaimock 的剧本、隔离的 Claude Code（配置目录里每个钩子事件挂一个
`http` 钩子与一个记下 `$PPID` 的 `command` 钩子，互相对证）。结果在 `evidence/`，一个情形一份 JSON。要 vidaimock 与原版 `claude`。

## 结果

### E1：Claude Code 在新协议下每个请求带什么（`evidence/mcp.json`）

顺序是 `server/discover` → `tools/list` → 约 1 秒后 `subscriptions/listen` → `tools/list` → `tools/call`，全程
`MCP-Protocol-Version: 2026-07-28`。请求头只有 `accept`、`accept-encoding`、`connection`、`content-length`、`content-type`、`host`、
`mcp-method`、`mcp-name`、`mcp-protocol-version`、`user-agent: claude-code/2.1.341 (sdk-cli)`。`_meta` 只有协议版本、
`clientInfo`、`clientCapabilities`；工具调用另带 `claudecode/toolUseId`（每次不同）与 `progressToken`。

**没有任何能把几次调用认作同一个会话、同一个进程的东西。** 会话 ID 承担的事，协议里找不到替身。

### E2：服务器能不能自己认出是哪个进程连的（`evidence/peer_lookup.json`）

* 守护者与客户端在同一台机器上，连接走回环。服务器手里有对端端口；本机上谁占着它，操作系统知道（`psutil.net_connections`，
  `ss -p` 同理）。实测反查一次 4–6 ms（扫全表 80–130 条连接），拿到 pid、名字、启动时间、命令行；进程被杀，`pid_exists`
  立刻为假。
* **事后轮询靠不住**：每 20 ms 采一次连到守护者的连接，同时跑一次 `loommux board snapshot`，20 轮里只抓到 4 次。一次性的客户端
  连上、问完、断开太快。所以认人只能在门上、请求进来的那一刻做：那时连接一定在。
* 此刻连着每天那台守护者（8811）的：三个 `claude`（祖先链 `claude ← bash ← Relay ← SessionLeader ← init`，其中两个的命令行带
  `--resume <会话 id>`）、dsh（`MainThread ← bash ← just ← … ← bash ← Relay`）、守护者自己拉起的 kernel（祖先链走到 `loommux serve`）。

### E3：宿主在祖先链的哪一层（`evidence/bash.json`、`subagent.json`）

* Claude Code 经 MCP 连：对端就是 `claude.exe` 进程本身。
* Claude Code 的 Bash 工具里 curl：`curl ← bash ← claude.exe`。宿主在祖先链上，**而且正是此前以 MCP 身份连过的那个 pid**。所以有
  一条不靠进程名的规则：沿祖先链往上，第一个服务器已经认得的宿主就是它。
* kernel 里经 `Kernels` 发的请求：祖先链走到守护者自己（kernel 是它拉起的）。这时不往上走，按“这是哪台 kernel、它的宿主是谁”
  递归；kernel 发的请求本来就署名（命令行与 `Kernels` 的 `--caller`，默认取 `LOOMMUX_KERNEL`），守护者也知道自己每台 kernel 的 pid。
* **subagent 的 MCP 调用与主 Agent 来自同一个进程**：单靠进程分不开主 Agent 与 subagent（今天的 MCP 会话也分不开）。

### E4：Claude Code 的钩子说了什么（全部情形）

* 每个钩子事件都带 `session_id`（与 `transcript_path`、`cwd`）；`PreToolUse`、`PostToolUse` 另带 `tool_name`（MCP 工具是
  `mcp__<服务器>__<工具>`）、完整的 `tool_input`、`tool_use_id`、`mcp_server`。
* subagent 里的调用另带 `agent_id`、`agent_type`（`SubagentStart`、`SubagentStop` 也带），主 Agent 的不带。
* **`tool_use_id` 与 MCP 请求 `_meta` 里的 `claudecode/toolUseId` 是同一个值**（主 Agent 与 subagent 都核对过）：一次 MCP 调用
  能精确对到发它的会话与 Agent。
* **`http` 钩子是 Claude Code 进程自己发的**（对端 pid 就是 `claude.exe`）：服务器凭对端端口，能把这个进程与它的 `session_id` 对上。
  `command` 钩子的 `$PPID` 也是它。
* `SessionStart` 的 `http` 钩子在五个情形里一次都没到服务器，`command` 钩子照常触发。原因没有查。

### E5：Claude Code 被杀以后各方看到什么（`evidence/kill9.json`、`term.json`）

| | SIGKILL | SIGTERM |
|---|---|---|
| 服务器察觉断开、取消在途的工具调用 | 4–6 ms | 1–2 ms |
| 3 秒后进程表里还有它吗 | 没有 | 没有 |
| `SessionEnd` 钩子 | **没来** | 来了（`reason: other`） |

强杀时只有“进程不在了”这个事实是可靠的；`SessionEnd` 不能当成宿主离开的唯一信号。

## 七件事，各自的等价物

| # | 今天借会话 ID 做的 | 效果与价值 | 没有会话 ID 时 | 依据 |
|---|---|---|---|---|
| 1 | 默认 kernel（没写号就用会话的默认） | 每次调用省掉号，像 `functools.partial`、kubectl 的 context | 钥匙换成宿主进程（请求进来时认，E2、E3），与今天一样（subagent 一样共用）；要细，用钩子的 `session_id` + `agent_id` 经 `tool_use_id` 对到调用（E4），`--resume` 重启后默认还在、subagent 各有各的 | E2、E3、E4 |
| 2 | `use()` 不写参数，说出“我在哪” | 上下文压缩以后问一句就知道 | 同 1 | 同上 |
| 3 | 按住：会话的 `GET` 流开着、有默认，就替它按住默认那台 | 给运维“宿主还活着”的信号，分“有声明 / 没声明”，筛选“离开多少分钟” | 守护者自己看进程表：宿主进程在不在、什么时候不在的。不靠长流，强杀也看得见，与 MCP 哪一版无关，命令行、dsh、aktant 一视同仁 | E2、E5 |
| 4 | 会话的清理（没请求也没流满 30 分钟就删） | 门里记的东西不堆着 | 宿主进程不在了（再给一个重启的窗口）就删：照进程的事实，不照 SDK 的 30 分钟 | E2、E5 |
| 5 | 日志关联（`mcp.session.*`、`mcp.default`） | 复盘时串起一个会话的事件 | 日志记宿主身份：pid、启动时间，有钩子时加 `session_id`；后者能直接对上 transcripts 归档里的那份对话 | E4 |
| 6 | 哪些 kernel 算“我在用”：设为默认才算，`--kernel` 看一眼不算 | 看不算用 | 规则照旧，只是钥匙换了：`use` 申请或接上才记到宿主名下 | — |
| 7 | `use()` 只说这个会话自己 | 不诱导 Agent 去挑别人的命名空间 | 同 1 | — |

身份从“协议发的令牌”换成“操作系统里的事实”（pid + 启动时间，hora 的桌面认主人也用这一对），想细到会话与 Agent 再用 Claude Code
自己报的 `session_id`、`agent_id`。这件事与 MCP 是哪一版无关：今天的旧协议门上就能换，迁到无会话的门上照样成立。

运维要的两个信号由此各回各的源头：**宿主还活着吗**是操作系统的事实，守护者自己读，像看板读 cgroup；**模型最后一次动这台 kernel**
是 kernel 对象上的 `touched`，由命令写下。两者组合就是回收要看的那张表：宿主在且最近动过（在用）、宿主在而久没动（多半在等人回话，
别收）、宿主不在而刚动过（重启或崩了，等一等）、宿主不在且久没动（可以收）。

## 拿不准、没做的

* **祖先链的规则写成什么样。**“第一个服务器认得的宿主”要求宿主先以 MCP（或钩子）身份连过；只有 Bash 的 Agent 从没这样连过时，
  命令行进程往上是 `bash ← claude`，要另一条规则（例如终端会话那个交互 shell 的直接子进程），它依赖 WSL 进程树的形状（`Relay`、
  `SessionLeader`），边界没推完。hora 伙伴（由 kernel 拉起的 claude）应当经“碰到自家 kernel 就递归”自然接上，没实测。
* **反查的开销。**`psutil.net_connections` 每次扫全表；一条 TCP 连接认一次即可（同一个对端端口就是同一条连接）。按
  `/proc/net/tcp` 的 inode 定向查会更省，没量。
* **不在本机的客户端**（Windows 那一侧经镜像网络连进来、隔着代理、另一台机器）反查不到，落进“认不出宿主”；只看得见同一个用户的进程。
  Windows 那一侧没实测。
* **交互式的 Claude Code。**全部情形都是 `claude -p`；交互式会话的钩子与连接形状没测（E2 的快照里看到的三个 claude 是交互式的，
  连接形状与 `-p` 一致）。
* `SessionStart` 的 `http` 钩子为什么不到，没查。

## 要小亮定的

* 默认的钥匙用哪一层：宿主进程（零配置，行为不变）、Claude Code 的 `session_id` + `agent_id`（要配一个钩子，换来重启后默认还在、
  subagent 不再共用默认）、或者不要默认、每次写号。
* 在场簿那个“谁都能踩的按钮”（`heartbeat`、`POST /kernels/{kernel}/attend`、`loommux attend`）还留不留：设计的前提是“同一台
  电脑上”，这个前提一直成立的话，宿主存活由守护者自己看，按钮只剩给不在本机的客户端。

## 顺带看到

* 这次的 kernel 有一条连到守护者的连接停在 `CLOSE_WAIT`：守护者那头已经关了，kernel 里客户端这头没关，像是连接池里留着一条半关的连接。
* postcard 的 `just check` 第一步就停：docparts 要求的书帖配置 `.quire/config.toml` 它还没有（与 ipyagent#006 同一种情形），代码的测试全过。
