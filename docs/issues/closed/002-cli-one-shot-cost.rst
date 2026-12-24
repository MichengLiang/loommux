# 002 命令行每调用一次约 620 ms，守护者、网络与 kernel 合起来只占十几毫秒

:发现: 2026-11-30，小汤，与小亮量命令行开销、推它的控制模型时
:代码版本: ``3b4cdea``
:性质: 缺陷
:影响: 只有 Bash 的 Agent 每一轮都走命令行：每次调用多等约 0.6 s，并发时 CPU 被重复的导入占满（32 个同时发 2 s）
:涉及: ``src/kernel_wait/cli.py:26-37、81-114、228-288``、``src/kernel_wait/delivery.py:65-80``、``src/kernel_wait/kernel.py:36``、``docs/explanation/design.rst:914-984``
:相关: ``Hypermorph#151 一次性终端投影：对象命令那一半等它``

## 现象与复现

守护进程 ``kernel-wait serve --port 0 --announce``，领一个 kernel（``perf``），kernel 里执行的是 ``pass`` 与 ``1``。每条跑 7 次
取中位数（2026-11-30，WSL2，Python 3.13，共享 ``.venv``）：

.. list-table::
   :header-rows: 1

   * - 怎样调用
     - ``cell``
     - ``look``
     - ``wait``
     - 快照
   * - 命令行 ``kernel-wait …``
     - 627 ms
     - 630 ms
     - 624 ms
     - 460 ms
   * - curl 打门上的路由
     - 16 ms
     - 11 ms
     - 5 ms
     - 4 ms
   * - IPython 里的句柄（长连接）
     - 14.5 ms
     - 7.9 ms
     - 3.1 ms
     - 1.5 ms
   * - 只用标准库 ``http.client`` 的 Python 小客户端打 ``/look`` 路由（新进程）
     -
     - 35 ms
     -
     -

醒来那一页第一行写着 kernel 里的执行只用了 2–3 ms。回环上建一条 TCP 连接 0.35 ms（curl 的 ``time_connect``），复用连接
也只省这么多；一次 ``cell``/``look`` 请求的首字节约 9.7 ms，几乎都是守护者在等 kernel、等观察、画那一页。并发时差距放大：
8 个同时发，命令行 ``look`` 约 950 ms、curl 24 ms；32 个同时发，命令行 2.06 s、标准库小客户端 0.16 s（32 核，CPU 被重复的
导入占满）。32 是这台机器的核数，挑它只为看满载时的样子，不是使用场景里的并发数。

复测（2026-11-30 晚，Hypermorph 的导入合同落地以后：Hypermorph ``2556b667``、kernel-wait ``ed1d08d``）用下面的脚本，
连跑两轮。命令行与 curl 两条路；后两列是子进程里的猴子补丁，仓库不改：字节先判，以及它再加上推迟 ``serve`` 的导入。

.. code-block:: python

   """loommux#002 的测量：每条调用跑 7 次取中位数，命令行与 curl 两条路，外加两段子进程里的猴子补丁。

   在 workbench 根目录跑：``uv run --package kernel-wait python 002-measure.py``。仓库不改；守护进程与 kernel 跑完收掉。
   """

   import os
   import shutil
   import signal
   import statistics
   import subprocess
   import sys
   import time

   N = 7
   KERNEL_WAIT = shutil.which("kernel-wait")

   # --announce 让守护进程开始听以后往标准输出报一行实际地址：读这一行就知道它就绪了。
   # 不先去探端口：WSL 的 mirrored 网络里连没人监听的 127.0.0.1 端口要挂约 127 秒才超时。
   daemon = subprocess.Popen([KERNEL_WAIT, "serve", "--port", "0", "--announce"], stdout=subprocess.PIPE, text=True)
   url = daemon.stdout.readline().strip()
   env = {key: value for key, value in os.environ.items() if key != "KERNEL_WAIT_NAME"} | {"KERNEL_WAIT_URL": url}


   def run(*argv: str) -> str:
       return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout


   def median_ms(*argv: str) -> float:
       spans = []
       for _ in range(N):
           start = time.perf_counter()
           run(*argv)
           spans.append((time.perf_counter() - start) * 1000)
       return statistics.median(spans)


   def curl(path: str, body: str | None = None) -> list[str]:
       method = ["-X", "POST", "-H", "content-type: application/json", "-d", body] if body is not None else []
       return ["curl", "-sf", *method, f"{url}{path}"]


   # 子进程里先装补丁、再导入命令行：字节先判（o200k 是字节级 BPE，token 数不超过 UTF-8 字节数，字节数在上界以内就不必取词表）；
   # 推迟 serve 的导入（只有 serve 用的两个模块换成空壳，别的命令不碰它们）。
   BYTES_FIRST = """
   from kernel_wait import delivery
   def deliver(raw, *, full_output):
       text = delivery.visible(raw)
       return text, full_output or len(text.encode()) <= delivery.LIMIT or delivery.tokens(text) <= delivery.LIMIT
   delivery.deliver = deliver
   """
   SERVE_DEFERRED = """
   import sys, types
   sys.modules['hypermorph.http.server'] = types.SimpleNamespace(RuntimeServer=None)
   sys.modules['kernel_wait.http'] = types.SimpleNamespace(create_app=None)
   """


   def patched(patch: str, *argv: str) -> list[str]:
       program = patch + f"import sys\nfrom kernel_wait.cli import main\nsys.argv = {['kernel-wait', *argv]!r}\nmain()\n"
       return [sys.executable, "-c", program]


   try:
       run(KERNEL_WAIT, "daemon", "create", "--name", "perf")
       run(KERNEL_WAIT, "wait", "perf", "--wait", "60", "--silence", "60")  # 等它启动好
       calls = {
           "cell": (["cell", "perf", "--source", "pass"], "/kernels/perf/cell", '{"source": "pass"}'),
           "look": (["look", "perf", "--source", "1"], "/kernels/perf/look", '{"source": "1"}'),
           "wait": (["wait", "perf"], "/kernels/perf/wait", "{}"),
           "board snapshot": (["board", "snapshot"], "/objects/board/snapshot", None),
       }
       print(f"{'':16}{'命令行':>10}{'curl':>10}{'字节先判':>10}{'两处合起来':>12}")
       for name, (argv, path, body) in calls.items():
           cli = median_ms(KERNEL_WAIT, *argv)
           http = median_ms(*curl(path, body))
           bytes_first = median_ms(*patched(BYTES_FIRST, *argv))
           both = median_ms(*patched(BYTES_FIRST + SERVE_DEFERRED, *argv))
           print(f"{name:16}{cli:>10.0f}{http:>10.1f}{bytes_first:>10.0f}{both:>12.0f}")
       bare = median_ms(sys.executable, "-c", "pass")
       imported = median_ms(sys.executable, "-c", "import kernel_wait.cli")
       print(f"空解释器 {bare:.0f} ms；import kernel_wait.cli {imported:.0f} ms（含解释器）")
   finally:
       # SIGTERM：守护进程先收掉全部 kernel（各自的 cgroup scope 随之结束），再关网络。
       daemon.send_signal(signal.SIGTERM)
       print("守护进程退出码", daemon.wait(timeout=60))

.. code-block:: text

                          命令行      curl      字节先判       两处合起来
   cell                   710      17.6       541         436
   look                   745      15.0       568         415
   wait                   715       6.3       580         416
   board snapshot         566       5.4       555         415
   空解释器 11 ms；import kernel_wait.cli 453 ms（含解释器）

   cell                   695      14.0       541         422
   look                   692      13.3       550         420
   wait                   775       8.0       628         466
   board snapshot         624       5.5       602         466
   空解释器 12 ms；import kernel_wait.cli 489 ms（含解释器）

这两轮都比上面那张表慢一成左右：那时机器的 IO 压力时有时无，稍早同一台机器上另一次量 ``import kernel_wait.cli`` 是约 405 ms。同一轮里的
几列可以互相比，跨轮的数只看量级。量级没有变：命令行约 0.7 s，curl 5–18 ms；两处补丁合起来省约 280 ms，仍是 curl 的
二三十倍。Hypermorph 的包根变成目录没让命令行变快：命令行在顶层导入 ``PythonClient``、``Runtime``、``describe_type`` 与
``TyperProjection``，省下的那部分它拿不到。

## 原因

命令行是一位完整的观察者：它在自己的进程里连上守护者，用 ``kernel_wait.cell``/``look``/``wait`` 自己等、醒来自己画那一页
（``cli.py:228`` 的 ``_print_page`` → ``Wakeup.__repr__``）。每次调用是新进程，这些都从零装起。``cell pass`` 的 627 ms 拆开：

* 解释器 10 ms。
* ``import kernel_wait.cli`` 约 385 ms（实测 ``-X importtime`` 与墙钟）：

  * ``serve`` 才用得上的服务器栈：``cli.py:26`` 的 ``RuntimeServer``、``cli.py:34`` 的 ``create_app``（FastAPI、anycorn），推迟到
    ``serve`` 里导入时省约 170 ms；
  * ``cli.py:112-114`` 在模块顶层 ``describe_type(Daemon)``、``describe_type(Kernel)``、``describe_type(Board)``，为的是 Typer 投影
    “帮助不连服务”；领域类住在 ``application.py``、``kernel.py``，于是 jupyter_client（经 ``process.py``，约 75 ms）与整个 IPython
    （``kernel.py:36`` 的 ``HistoryAccessor``，约 50 ms）随之进来；
  * ``import hypermorph`` 约 120 ms：写下时包根把全部工具立即导入。Hypermorph 的导入合同（那边设计文档的“导入：包根是目录”）落地以后
    包根只剩一份目录，但命令行顶层要的客户端、运行时、描述与 Typer 投影仍是一份闭包，所以复测没有变小。

  这几块是从 ``-X importtime`` 的累计列读的，累计里含着共同的依赖（pydantic、anyio 这些只导入一次，却记进最先碰到它的
  那一块），彼此重叠：170、75、50、120 加起来超过 385，不能相加。每一块说的是“单把它推迟能省多少”的量级。
* 加载 ``o200k_base`` 词表约 150 ms：``delivery.py:73`` 的 ``tokens()`` 不论文字多短都取词表，空输出也付。其中下载早已缓存
  （``/tmp/data-gym-cache/``），Python 解析 20 万条 base64 约 80 ms，Rust 构造 ``CoreBPE`` 约 55–75 ms；后者是进程内存里的结构，
  存不进文件。只看字节数先判一次（o200k 是字节级 BPE，token 数不超过 UTF-8 字节数）可省掉它：实测 617 → 468 ms。
* 建 httpx 客户端（含 SSL 上下文，连的是 ``http://`` 也建）、事件循环、观察会话与往返约 70 ms。

推迟 ``serve`` 的导入加字节先判，两处合起来 ``cell`` 627 → 372 ms、``board snapshot`` 460 → 364 ms（子进程里猴子补丁实测，
仓库未改）。再往下是 Hypermorph 包根与描述类型的导入。

门上的路由（``http.py:123``）在服务端调同一组函数画同一页，词表在守护进程里只加载一次，所以 curl 13 ms 拿到的页与命令行
逐字相同。

这是设计的缺陷，不只是实现慢。设计文档“考虑过、因何不取”否掉“命令行像 curl 一样敲 HTTP 路由”，凭的是“命令行手里就有同一组
函数，绕一道路由只是多一层网络形状的转述”；实测推翻了这个前提：手里那组函数每次要付六百多毫秒，路由十几毫秒。前提错了，
修复要落在设计上（推翻那一条，重写命令行的控制模型），不是在实现里挤时间。

为什么一次性调用的这份成本要紧：命令行是主要的入口。小亮 2026-11-30：“命令行的场景肯定就是高频的……主流的使用的入口……
需要精心的调整、设计、适配。”只有 Bash 的 Agent 每一轮都走它。

## 方向

这些是 2026-11-30 与小亮几轮讨论推出来的，供改设计时接着推，不是定论：

* **控制模型随会话的寿命走，不随媒介走。** 一次性的调用（Bash 工具、脚本）是信使：一次请求、一次回答，状态在守护者那里；常驻的
  会话（``board watch``，以后的看板 TUI、``attach``）一个进程里有多次往来，带完整客户端、吃观察推送，启动只付一次。``claude -p``
  与交互模式、``psql -c`` 与 ``psql``、``ps`` 与 ``top`` 都是这两种并存。``wait --wait 900`` 挂得久，仍是一次性的：等待在门里。
* **命令行是手，kernel 是工作台。** 命令行管 kernel 的生死（create、restart、interrupt、recycle）、把代码递进去带回那一页
  （cell、look、wait）、看全局（board）；要丰富能力（任意的 ``until=``、切片读 ``Outputs``、领别的 kernel）就交一格进 kernel 用
  Python。
* **静态的事实在它变的那一刻做好，运行时的事实用的那一刻去问主人。** 命令树、参数、帮助、格子头的选项生在源码里，开发时生成、
  门禁 ``--check`` 核对、随包发出（照 Hypermorph ``protocol.paths.json`` 与 ``client_api`` 的先例）；kernel 的此刻、守卫、醒来的页
  只在守护者那里。版本对不上由 Hypermorph 的契约在执行前报出。
* 于是一次性的命令打门上的路由：``cell``/``look``/``wait`` 打三条页面路由，对象命令打 Hypermorph 的逐命令路由
  （``POST /objects/{id}/commands/{name}``），按状态码退出。对象命令那一半等 Hypermorph 的一次性终端投影（Hypermorph#151）。
* 设计文档“考虑过、因何不取”里“命令行像 curl 一样敲 HTTP 路由”一条的理由是“手里就有同一组函数；绕一道路由，只是多一层网络
  形状的转述”。命令行本来就走网络（``PythonClient.remote``），区别只在等待与画页住在哪个进程；“手里有同一组函数”每次要付
  六百毫秒。这一条要推翻，推翻时写进实测。

否掉的路：

* **运行时缓存静态描述，按哈希失效。** 把开发时该做的活推给每个使用者的第一次运行，还要另造失效规则；生成视图加门禁就是
  这个工作区对“第二份”的答案。
* **在命令行旁另起一个常驻进程（Mercurial 的 chg、Nailgun 那样）。** 常驻的热进程已经有了，就是守护者与它的门；再起一个是
  第二份热缓存。
* **只做推迟导入与字节先判。** 能到约 370 ms（导入合同之后那两轮约 420 ms），仍比打路由慢二三十倍，且一次性的进程照旧背着观察会话与完整客户端。

纯 curl 走过一轮（领、等、交多行格子、出错、忙时再交、翻历史、中断、回收）：路由好用，那一页与响应头（slot、ticket、reason）
都在。磕绊在客户端手感：多行源码要先编成 JSON（借 ``jq -n --arg``）；409 时 curl 仍以 0 退出，加 ``-f`` 又吞掉原因；每次写 URL；
页面路由交纯文字、对象协议交 JSON 信封（历史里的原文带 ``\u001b`` 转义）。命令行补的正是这些，没有一样要在客户端里等或画页。

## 修复要守住的

* stdout 上的那一页与 IPython 里 ``repr(await kernel_wait.cell(...))``、路由交回的 ``text/plain`` 逐字相同。
* 退出码：拿到那一页 0（不论醒来的原因）；选项或格子头写错、同一个说法两处都说了 2，什么都不交；没有这个 kernel、守卫拒收、
  连不上、在没交出地址的 kernel 里没写 ``--url`` 1；Ctrl+C 130。
* 地址与署名：``--url`` 默认取 ``KERNEL_WAIT_URL``，再默认 ``http://127.0.0.1:8811``；环境里有 ``KERNEL_WAIT_NAME`` 而没有
  ``KERNEL_WAIT_URL`` 时不退回 8811。页面路由眼下不收署名（服务端用 ``PythonClient.local(runtime)``），kernel-wait 也没有声明
  ``Caller`` 的命令；以后要时给路由加 ``caller`` 查询参数，写法同 Hypermorph 的逐命令路由。
* Ctrl+C 与工具超时只是走开：连接断开，门里那次等待随之取消，格子与监视照常跑。
* 帮助与补全不连服务；格子头的语法只在 ``header.py`` 一处，命令行上的选项与源码第一行的格子头是同一套。
* ``--source`` 不给时读 stdin 到底；一个程序一组命令，``kernel-wait --help`` 全看得到。
* 常驻的命令（``board watch``、``kernel NAME watch``）照旧是完整客户端。

## 解决

:提交: ``0282da7``

修复落在设计上：设计 0fcca85 把命令行从“又一位客户端”改成信使，控制模型照它的寿命：一次调用一个请求，用 Hypermorph 的一次性
终端投影（Hypermorph#151，hypermorph.oneshot）。实现 0282da7：入口 kernel_wait/cli.py 只导入标准库、Hypermorph 的一次性运行器、
kernel_wait.header 与 kernel_wait.names；daemon、board、kernel NAME 三组读随包的 oneshot.json 挂上，一条命令取一次描述核对契约、
再打一次逐命令路由；cell、look、wait 用 post 打门上的三条路由，那一页原样写到 stdout；serve 与 watch 走到时才导入重的部分。
帮助读随包的 help.json；两份生成物由 scripts/export_terminal.py 写出，测试核对逐字节一致。

改后实测（2026-11-30，kernel-wait 0282da7、Hypermorph 4215f751 之后，本机回环，``--port 0 --announce`` 的真守护进程，
.pyc 已热，各 7 次中位数；空解释器约 10 ms）：

.. list-table::
   :header-rows: 1

   * - 命令
     - 改前命令行
     - 改后命令行
     - curl 打路由
   * - ``cell``（``pass``）
     - 627 ms
     - 54 ms
     - 12 ms
   * - ``look``
     - 630 ms
     - 53 ms
     - 11 ms
   * - ``wait``
     - 624 ms
     - 47 ms
     - 6 ms
   * - ``board snapshot``
     - 460 ms
     - 47 ms
     - 4 ms

改前一列取自本记录“现象与复现”的第一次测量；同一天 IO 压力下的复测在 0.6–0.75 s 之间，量级相同。改后与 curl 之差是解释器
启动、导入入口（``-X importtime`` 累计约 29 ms，五次 28.5–30.1 ms；常量挪出 ``kernels.py`` 之前带着 ``asyncio`` 约 40 ms）与投影命令多取
一次描述。

新增的测试（tests/test_cli.py）：导入闭包里没有 httpx、typer、anyio、pydantic、IPython、jupyter_client、tiktoken、fastapi、asyncio；
随包生成物与源码逐字节一致；帮助不连服务；投影命令拒收的终端合同；格子头两处都说由门判 422→2；board watch 到点退出 0；
环境里的地址；其余旧测试改为进程内调用。
