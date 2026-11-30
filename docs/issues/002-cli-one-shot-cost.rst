# 002 命令行每调用一次约 620 ms，守护者、网络与 kernel 合起来只占十几毫秒

:发现: 2026-11-30，小汤，与小亮量命令行开销、推它的控制模型时
:代码版本: ``e516e24``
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
导入占满）。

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
  * ``import hypermorph`` 约 120 ms：包根把全部工具立即导入（Hypermorph 的事，见那边的导入合同）。
* 加载 ``o200k_base`` 词表约 150 ms：``delivery.py:73`` 的 ``tokens()`` 不论文字多短都取词表，空输出也付。其中下载早已缓存
  （``/tmp/data-gym-cache/``），Python 解析 20 万条 base64 约 80 ms，Rust 构造 ``CoreBPE`` 约 55–75 ms；后者是进程内存里的结构，
  存不进文件。只看字节数先判一次（o200k 是字节级 BPE，token 数不超过 UTF-8 字节数）可省掉它：实测 617 → 468 ms。
* 建 httpx 客户端（含 SSL 上下文，连的是 ``http://`` 也建）、事件循环、观察会话与往返约 70 ms。

推迟 ``serve`` 的导入加字节先判，两处合起来 ``cell`` 627 → 372 ms、``board snapshot`` 460 → 364 ms（子进程里猴子补丁实测，
仓库未改）。再往下是 Hypermorph 包根与描述类型的导入。

门上的路由（``http.py:123``）在服务端调同一组函数画同一页，词表在守护进程里只加载一次，所以 curl 13 ms 拿到的页与命令行
逐字相同。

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
* **只做推迟导入与字节先判。** 能到约 370 ms，仍比打路由慢十倍，且一次性的进程照旧背着观察会话与完整客户端。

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
