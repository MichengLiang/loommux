# kernel-wait

格子只启动，等待在别处。

一个 HTTP 网关驱动一个 ipykernel。内核里的代码把自己感兴趣的事登记成**监视**（一个有名字的
awaitable），格子登记完就结束；客户端发一个 `POST /wait`，请求被有意挂起，直到某个监视结束、
被等的东西沉默了太久、或者总时长用完。等待只是观察：断开连接就是放弃，内核里什么都不用收拾。

这是 `projects/loommux/docs/rebuild-brief.md` 第 5 节那个等待模型的第一次实现，独立于 loommux，
建在它重建时要用的轮子上（jupyter_client 的异步接口加 AnyIO）。

## 跑起来

```sh
just story   # 八幕旅程：起真实的网关与内核走一遍，每一幕带断言，约 22 秒
just serve   # 起网关手动试用：http://127.0.0.1:8811/docs
just check   # ruff format、ruff check、basedpyright
```

项目自带环境（`.venv`，Python 3.13.16），不属于 workbench 的 uv 工作区。

## 故事

主角是驱动内核的客户端：一段脚本，或者一个 Agent。被等待的是一条分阶段的后台管线
（`story/journey.py` 里的 `Pipeline`）。下表是 `just story` 走出来的八幕。

| 幕 | 客户端做了什么 | 看到了什么 |
|---|---|---|
| 一 启动 | 一个格子定义管线，登记 `pipeline`、`ready`、`halfway` 三个监视 | 格子立即返回，三个监视在运行 |
| 二 等就绪 | `POST /wait on=["ready"]` | 被卡住后醒来，`ready` 结束 |
| 三 内核是空的 | 等 `halfway`（处理满 4 条）的同时发一个格子读变量 | 格子立即返回；谓词成立，监视说 `'4 items processed'` |
| 四 卡住了 | 等 `pipeline`，静默时限 1.5 s | 管线停在等批准，沉默到时限后返回 `silent` 和最后几行；发格子批准后结束 |
| 五 放手 | 等了一会儿就断开连接；管线结束后再等同一个地址 | 网关里的等待者为 0，管线照常运行；回来等时立即拿到完整输出 |
| 六 谁先到 | `on=["shipped", "broke"]` | `broke` 先结束，回执说明 `shipped` 仍在运行 |
| 七 旁观 | 一条 SSE 读 5 条后断开，第二条带 `Last-Event-ID: 5` | 续读到当前位置，编号连续无重复；之后的输出实时到达 |
| 八 意外 | 监视抛异常、被取消；前台格子被中断、被占住；重启内核 | 见"实测结论" |
| 尾声 | 不给地址地等；全部结束后再等；等不存在的地址 | 最先结束的那个；`nothing_pending`；HTTP 404 |

## 形状从哪里来

**服务于谁。** 调用方每一次醒来都有代价（对 Agent 是一轮推理），所以它要一次说清"等什么、最多等
多久、多久没动静算卡住"，然后被卡住，醒来时直接看到结果。

**轮子给的约束。**

| 事实 | 对设计的约束 |
|---|---|
| 主壳的格子串行：一个格子在等，后面的格子都排队 | 等待不能发生在格子里 |
| 事件循环在格子之间、在异步格子等待期间照常转；同步阻塞的格子占住它 | 监视住在主循环上，而且必须让出 |
| 内核往外发消息不受占用影响，并带着发出者上下文里的父消息头 | 输出可以按父消息头归属到监视 |
| 中断只取消前台格子，循环上的任务存活 | 监视不会被执行者拖累 |

**推出的形状。**

1. 等待条件是 Python，所以写在内核里；它要等的原语在主事件循环上，所以它也跑在主事件循环上，
   不放进子壳——子壳是另一条线程，要跨线程等主循环上的原语。这就是监视：
   `watches.start(名字, awaitable)`，登记即返回。
2. 监视的输出要能和格子、和别的监视分开，所以每个监视用自己的父消息头发布
   （`set_thread_parent`）；网关按父消息号把消息归到地址。
3. 时限属于等的人，并且在内核被占住时也得走，所以两个计时器在网关。网关只观察记录，
   不向内核发任何东西，放弃等待也就没有任何东西要取消。

格子自己也是一个地址（它的提交序号），`POST /cells` 就是"提交，然后在它的地址上等"。
一次执行和一次等待是同一个机制。

**先发生、后来等，为什么不会漏。** 被等的状态是保持住的：结束了的地址一直是结束的；内核里
`anyio.Event` 置位后一直置位，`Condition.wait_for(谓词)` 进来先查一次状态。没有哪个环节依赖
"事件发生的那一瞬间有人在场"，所以不需要序列号。

## 内核里怎么写

登记处 `watches` 由扩展 `kernel_wait.kernelside` 放进用户命名空间（内核以 `--ext` 加载它，
重启后自动回来）。

```python
watches.start("pipeline", pipeline.run())  # 活儿本身可以是监视：它的打印喂它的静默计时器
watches.start("ready", pipeline.ready.wait())  # 等一个事件
watches.start("halfway", pipeline.reached(4))  # 等一个值：Condition.wait_for(lambda: processed >= 4)
watches["ready"].cancel()
```

监视打印什么、返回什么，等它的人醒来就看到什么。名字在监视运行期间唯一。
长时间的同步工作放进线程或子进程，再用线程安全的方式置位事件，否则它会占住所有监视。

## HTTP 面

| 请求 | 作用 |
|---|---|
| `POST /cells {source, wait=10, silence=10}` | 提交格子并在它的地址上等 |
| `POST /wait {on=[], wait=10, silence=10}` | 在若干地址上等；`on` 为空是"此刻还没结束的任何一个" |
| `GET /stream?after=N` 或 `Last-Event-ID: N` | SSE 旁观流水，事件编号就是游标 |
| `GET /status` | 正在执行的格子、等待者数量、游标、各地址状态 |
| `POST /interrupt`、`POST /restart` | 中断前台格子（信号发给内核的整个进程组）、重启内核 |

回执的 `reason`：`finished`（带 `address`、`status`、`error`、`elapsed`、完整 `output`）、
`silent`（带 `silent_seconds` 与各地址的最后几行）、`timeout`、`nothing_pending`。每个回执都有
`waited`、`pending`（还在运行的地址）、`busy`（正在执行的格子，没有则为 null）、`cursor`。
静默从"本次调用开始"与"最后一次输出"中较晚的一刻算起；两个时限同时到，报告静默
（`projects/loommux/docs/silence-design.md` 第 4.3 节的规则）。

## 抄了谁

| 这里的 | 来自 | 取了什么 |
|---|---|---|
| 格子启动，别处等待；不指名地等下一个 | shell 作业控制：`cmd &`、`wait`、bash `wait -n` | 启动与等待分离 |
| 登记一个监视 | Erlang `monitor` 与 `receive … after` | 登记不阻塞，结束时得到消息，超时由等的人定 |
| 等一个值 | Mesa 管程（Lampson 与 Redell，1980） | 状态加谓词，醒来重查 |
| 挂起的 `POST /wait` | Consul 阻塞查询（`?index=&wait=`） | 读操作挂到有变化或时限到；放弃没有代价 |
| `reason` | Expect（Libes，1990）与 pexpect 的 `expect([…, TIMEOUT, EOF])` | 超时也是一种结果，返回值说明是哪一种 |
| 总时长与静默 | HTTP 读超时、CI 的 `no_output_timeout` | 两个计时器，各管一件事 |
| 监视用打印报平安 | systemd `sd_notify` 的 `STATUS=` 与 `WATCHDOG=1` | 被监督者在约定的通道上自己说话 |
| `/stream` 的续读 | SSE 的 `Last-Event-ID` | 游标 |

## 轮子

| 轮子 | 用在哪里 |
|---|---|
| ipykernel | 监视的父消息头；`--ext` 加载内核侧扩展 |
| jupyter_client | `AsyncKernelManager`、`AsyncKernelClient`；`KernelSpecManager` 作为内核规格的扩展点 |
| anyio | 监视的任务组与取消作用域；`move_on_at` 做两个时限；`Event`、`Condition` |
| FastAPI、uvicorn | HTTP 面 |
| sse-starlette | `/stream` |
| httpx、httpx-sse | 客户端 |

版本在 `pyproject.toml` 与 `uv.lock`；这里只说谁干了哪件事。

## 实测结论

第八幕回答的是 `projects/loommux/spikes/03-kernel-background-waits/REPORT.md` 第 5 节没有覆盖的问题。

换了轮子之后，`just story` 会把这一幕重走一遍：带断言的部分当场失败，其余的把实测数字打出来。

| 问题 | 结论 |
|---|---|
| 监视抛异常 | 等它的人醒来：`status=error`，`error` 是 `类型: 消息`，输出里带回溯 |
| 监视被取消（`watches[名字].cancel()`） | 等它的人醒来：`status=cancelled` |
| 中断前台格子会不会波及监视 | 不会。异步格子以 `CancelledError`、同步格子以 `KeyboardInterrupt` 结束，监视照常返回 |
| 前台格子占住事件循环时 | 到期的监视要等格子结束才跑；期间 `wait` 的回执带 `busy` |
| `%%bash` 与 `!command` 让不让出事件循环 | 不让：两者都占住，监视要等格子结束 |
| 重启内核 | 没结束的地址记为 `lost`，等它们的人立即醒来；扩展随 `--ext` 回来 |
| 监视的父消息头要不要用私有属性 | 不用。`set_thread_parent` 只改当前上下文，普通线程的输出不被带偏 |
| 能不能用 Comm 报告监视结束 | 不能：Comm 的父消息头取自创建任务的格子，改不掉 |

顺带查实的一件：FastAPI 的原生 SSE（`fastapi.sse`）在客户端带着积压断开时，会抛出
`BrokenResourceError` 并记成一条 ASGI 异常；`tmp/sse_disconnect_repro.py native` 可复现，换成
`starlette` 参数则没有，所以 `/stream` 用 sse-starlette。截至 2026-11 上游仍如此，
[discussion #15725](https://github.com/fastapi/fastapi/discussions/15725) 在跟踪；
根因的调查在 `playground/Hypermorph/docs/issues/closed/053-sse-keepalive-after-transport-end.rst`。

## 边界

- 一个网关驱动一个内核；内核自己退出（不是经 `/restart`）时，等待者不会被唤醒。
- 流水与输出保存在内存里，不做终端文本规范化（`\r` 重绘按原文记录）。
- 监视在主壳的格子里登记；子壳没有被使用。
- 只在 Linux（WSL2）上跑过。

## 文件

| 路径 | 内容 |
|---|---|
| `src/kernel_wait/kernelside.py` | 内核里的登记处 `watches`，IPython 扩展 |
| `src/kernel_wait/gateway.py` | `Kernel`：驱动内核、把消息归到地址、`wait`、`follow` |
| `src/kernel_wait/app.py` | HTTP 面 |
| `src/kernel_wait/client.py` | 客户端 |
| `story/journey.py` | 八幕旅程 |
| `tmp/sse_disconnect_repro.py` | FastAPI 原生 SSE 断开问题（上游讨论 15725）在真实 uvicorn 上的最小复现 |
