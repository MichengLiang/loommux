# loommux 的测试：分几层、怎样判、什么时候跑什么

维护者在两个时刻读这一篇：写一条新测试，要决定它属于哪一层、用哪个夹具、怎样等；改了东西，要决定跑哪些测试、等多久。
测试纪律本身（失败条件先于修订、顺序由事件建立、等待都有超时、结论只取决于被测的树）照 Hypermorph 的
``maintenance/testing.rst`` 与它的贡献指南“测试纪律”；这一篇只写 loommux 自己的事实推出的那一部分。命令见
:doc:`../../CONTRIBUTING` 的“命令”。


## 谁在什么时候要测试的回答

.. list-table::
   :header-rows: 1
   :widths: 16 22 36 26

   * - 时刻
     - 谁
     - 要回答的问题
     - 跑什么
   * - 改代码中
     - 主刀、分身
     - 我刚碰过的那一块还对吗；几秒
     - ``just t``：单元层，串行，一条超过一秒就红；``just t <路径>``：这些路径里的全部测试，8 个 worker。末尾都列出最慢的五条
   * - 提交一个工作包、收桌前
     - 提交的人；主刀
     - 这一包放进整个项目还对吗；一分钟上下
     - ``just check``：门禁，受检提交每次都跑
   * - 偶发时、改了并发与收尾的代码时
     - 改它的人
     - 结论是不是取决于机器的快慢
     - ``just stress``：只给两个核跑全量
   * - 想看全部、不要覆盖率
     - 谁都行
     - ——
     - ``just test``

每个提交都跑门禁，不像 Hypermorph 那样分出“包检查”。Hypermorph 分它，是因为门禁约两分钟、一张桌面十几个提交，
它有自己的门禁脚本可以长出第二种模式；loommux 的门禁是 docparts check 加页面工程的检查，测试并行、浏览器各起
守护者以后约一分钟出头（下文“门禁”的实测），一张桌面四到八个提交。门禁回到两分钟的量级时重议：
2026-12-14 已经到了，重新推的设计在 loommux#045。


## 已有的约束

.. list-table::
   :header-rows: 1
   :widths: 40 36 24

   * - 约束
     - 出处
     - 推出
   * - jupyter_client 的异步接口建在 asyncio 上，守护者的宿主必须跑 asyncio
     - :ref:`守护者一篇的约束 <守护者与它的对象：托管、此刻、读者与监督::约束>`
     - 测试只跑 asyncio 一种后端
   * - 门禁按输入的指纹记下“通过”，同一个指纹不再重跑
     - docparts 的 ``architecture.rst`` “同一组输入通过过，就不重跑”
     - 同一棵树每次给出同一个结论；判据不取决于机器快慢、别的测试做过什么
   * - docparts 的测试车道固定执行 ``pytest tests --basetemp=tmp/pytest``，工具的配置由项目自己的 ``pyproject.toml`` 决定
     - docparts ``build.py`` 的车道；它的 ``build-and-check.rst``
     - 门禁专用的参数要有一个只有门禁读的地方（下文“门禁”）
   * - 守护者停 kernel 用 ``shutdown_kernel(now=True)``，最后收到的是 SIGKILL
     - ``keeper/process.py`` 的 ``stop``；2026-12-01 实测
     - kernel 里的覆盖率要趁它活着取出（下文“覆盖率”）
   * - 回收收走这一生派生的全部进程；守护者被杀时由守夜人收
     - :ref:`一生一个 cgroup`、:ref:`守护者不在了，这一生自己收掉`
     - 测试跑完，机器上不留这次运行起的进程，这件事每次运行都核对（下文“守卫”的残留守卫）
   * - 测试的层级要能被机械认出，否则标签靠写的人自觉、会悄悄失真
     - Hypermorph ``testing.rst`` 的“一条轴”“守卫”
     - 层的边界是开端口、起子进程这样能拦下来的动作


## 三层：单元、集成与端到端

2026-12-01 实测 314 条：单进程 128 s，8 个 worker 27.6 s。按实际动用的资源分，不起子进程、不开 TCP 端口的 222 条合计
5.1 s；其余 92 条占了 90% 的时间：进程内的守护者领起真 kernel（71 条，经 ``systemd-run``）、起 ``python -m loommux``
的命令行或 ``serve``（8 条）、只开端口或起工具（13 条）。慢的就是这少数几十条，又与几百条毫秒级的测试混在同一批文件里。

.. list-table::
   :header-rows: 1
   :widths: 14 18 68

   * - 层
     - 标记
     - 允许的动作
   * - 单元
     - 不标（默认）
     - 单进程：不开 ``AF_INET``/``AF_INET6`` socket，不起子进程。允许线程与 ``AF_UNIX``；Runtime、kernel 对象、SQLite
       都在进程里。kernel 对象由 ``runtime.submit(kernel._accept, …)`` 喂确定的事件，读者由 Jupyter 消息喂。
   * - 集成
     - ``integration``
     - 其余全部：本机端口（进程内的门、MCP 门），工具子进程（``systemd-run``、``systemctl``），进程内的守护者领起的真
       kernel，以及把 loommux 当程序起成新进程（命令行、``serve``、旅程）。
   * - 端到端
     - ``e2e``
     - 建、装分发物：离线建 wheel、装进全新的环境，在那里起 loommux 的程序。

进程内的守护者领起的真 kernel 算集成，不算单元：它是第二个解释器，占一个 cgroup，依赖 systemd 用户实例，一条平均
一秒多；守卫凭 ``Popen`` 就认得出它。

层只在有时刻要选它、或者守卫要分它时才存在。端到端只收建、装分发物的测试，现在是一条：``tests/test_distribution.py`` 的冒烟
（约 7 s，:doc:`distribution`）。两样它都占：守卫把建、装分发物判为端到端（testguards 认得出 ``uv build`` 与 ``uv pip install``）；改代码中
不给路径的 ``just t`` 只跑单元层，要把它与集成层一起排除。

起 loommux 自己程序的测试仍算集成，不分进端到端。Hypermorph 分它们，是因为它有使用它的时刻：改代码中给路径的 ``just t`` 不跑端到端
（浏览器、安装分发物，一条十几秒）。loommux 找不到这样的时刻：改命令行时要跑的正是起命令行子进程的那几条，改监督时要跑的正是起真
kernel 的那几条；没有哪一次要单独选中或排除“起 loommux 程序的”测试。浏览器测试（Playwright）与旅程本来就是整条路，前者在 pytest
之外，后者在 pytest 里也只是一条集成测试。

层级写在夹具上：起守护者、起门的是夹具，用到它的测试随之归层；直接在测试体里起进程、开端口的测试自己标。
测试的层级取它自己的标记与它用到的全部夹具里最高的一个。2026-12-01 的记录里，模块级夹具 ``daemon_url`` 起的守护进程
只记在第一个请求它的测试名下——层级若按动作发生时正在跑的那条测试判，并行时谁先请求并不固定，判断会随顺序漂移。


## 守卫

守卫核对“标签与实际动作一致”：单元测试开了 TCP 端口或起了子进程，当场抛出并记下，这条测试在 teardown 判失败，
失败信息写明该标哪一层；吞掉异常的测试（``pytest.raises(ExceptionGroup)``）也逃不掉。机制与它的取舍住在工作区共用的
``testguards`` 包里（它的 ``docs/explanation/design.rst``；下文“守卫的家”）。

另外三道：

* 资源：本项目代码里的 ``ResourceWarning`` 让这次运行失败（``testguards`` 的资源守卫，照 Hypermorph 的“资源由开它的一方
  收尾”）。2026-12-01 打开 ``default::ResourceWarning`` 跑全量，零条；装上就锁住。
* 残留：测试运行时给环境打一个这次运行的记号，整场结束时还带着它的进程让这次运行失败，并列出清单。回收与守夜人承诺
  收走一生派生的一切，这道守卫让每次运行都核对这个承诺。守夜人的收尾是异步的，所以判之前有界地等一会儿；并行时
  只由主控判，排除测试进程自己与 worker。
* 线程里没接住的异常让这条测试失败（``error::pytest.PytestUnhandledThreadExceptionWarning``）。pytest 默认只把它记成一条
  警告：jupyter_client 的心跳线程在“拉起到一半就收”时空转重建 socket、以 zmq ``Too many open files`` 退出，就这样当了一段
  时间的警告（loommux#007，根在 jupyter_client 的 ``HBChannel``，loommux 不起心跳通道）。根因找到并修好之前不升级：
  那时它只在某些时序下出现，门禁会成为一枚硬币。

### 守卫的家

Hypermorph 的分层守卫与资源守卫住在它自己的 ``tests/support`` 里，不随包发出。loommux 要同样的守卫：抄一份，就有
两份机制各自演进（Hypermorph 为 AnyIO 换掉 ``FixtureDef.func`` 补过的那一处，第二份不会跟着补）。所以守卫成为工作区的
一个包 ``testguards``（``projects/testguards``），两个项目都用它。

守卫里属于项目的只有三样事实，写进项目自己的 pytest 配置：项目根（pytest 的 rootdir），哪些子进程运行的是“项目自己的程序”
（分出端到端，loommux 不写），哪些目录是本项目的代码（资源守卫按告警的位置判）。构建或安装分发物、运行测试自己建的
虚拟环境里的程序，这两条对谁都一样的规则留在包里。

项目显式加载它（根 conftest 的 ``pytest_plugins``），不用 pytest11 入口：工作区共用一个 ``.venv``，装上入口，每个项目的
pytest 都会被换掉 ``socket`` 与 ``Popen``。


## 后端只有 asyncio

测试只跑 asyncio，根 conftest 定义一次 ``anyio_backend``，理由指向 :ref:`守护者一篇的约束 <守护者与它的对象：托管、此刻、读者与监督::约束>`：
守护者的宿主必须跑 asyncio。
2026-12-01 的探针里，trio 参数项在守护者退出处以 ``ExceptionGroup`` 失败。AnyIO 插件以 auto 模式运行（写 ``async def
test_…`` 就够），``-p no:asyncio`` 关掉共享环境里的 pytest-asyncio，``strict_markers`` 在收集时报出没登记的标记。


## 共用的夹具

在测试里起守护者、领一台空闲的 kernel、开门、开 MCP 门的写法，在 2026-12-01 有 7 份一字不差的 ``_kernel`` 与另外几份
同形的；钉后端的写法 23 份，``nobody_stops`` 17 份，``test_lifeline`` 与 ``test_reaping`` 各有一份查 ``/proc`` 与 scope 的
小函数。它们收进 ``tests/support``（经 pytest 的 ``pythonpath`` 放上 ``sys.path``），夹具在定义处声明层级。

夹具交回一个异步上下文的工厂，测试体里写 ``async with daemon() as …``：守护者的任务组仍在测试体的作用域里，后台任务
出错会当场取消这条测试，而夹具收尾时才报的错，读的人要到 teardown 里去找。层级仍取自夹具，用到它的测试随之归层。

闸门：一格要“比闹钟活得久”时，它在 kernel 里等测试打开的一扇门（``tmp_path`` 下的一个文件），而不是睡一个比闹钟长的
时长。机器慢时，睡 2 秒的格子可能在 0.5 秒的闹钟之前就开始等，也可能等到闹钟响时已经睡完；闸门让“什么时候放它走”由
测试决定。


## 会收进程的代码怎样测

守护者收一生靠写 ``cgroup.kill``，收错了，收掉的就是它自己与周围的一切（:ref:`一生一个 cgroup`）。``boundary_of`` 的守卫因此把读到的
cgroup 与守护者自己的比。测试进程就是守护者，又常常跑在一台 loommux kernel 里，也就在一个 scope 里：守卫在测试里失守，收掉的是跑测试的
那台 kernel。所以测试守住两条，不论它以什么方式失败：

* **起真 kernel 的测试，守卫的“自己”总是真的。**只替换 kernel 那一侧的读数，换成 ``tmp_path`` 下的假目录，守卫失守时 ``cgroup.kill`` 写进那里。
  “自己”也换成假的，真实的 kernel 读数就在和一个假的“自己”比：守护者恰好在 kernel 启动途中收尾时，kernel 还在测试的 scope 里，守卫放过它，
  跑测试的 kernel 随之被收掉（loommux#032，2026-12-11 发生过一次）。
* **“读到的正是守护者自己的 cgroup”由单元测试证明。**这一种要把两侧都换成假的才造得出来，而 ``boundary_of`` 只读、只交回一个值，单独调它，
  没有进程，也没有人写 ``cgroup.kill``。

守住这两条，全量测试与门禁在 loommux kernel 里直接跑，不必另套一层 scope。


## 预算：变慢了有人知道

单条 60 秒的时限只防挂住：一条一毫秒的测试变成十秒，门禁照样全绿，没有一句提示；变慢的原因若在产品里，用的人也跟着等（loommux#037，
touchstone 来信）。所以另有一份预算：时限宽，到点打断；预算贴近估的数，跑完才说用了多久、超了多少。

* 单元测试默认一秒，写的人什么都不用标。``just t`` 不给路径时，准备或正文超过一秒就红（pytest-fail-slow）；给路径时起进程、开端口的本来就
  更久，只列出最慢的五条，拿来对跑之前估的数。一秒取自实测：2026-12-14 闲时单元层 407 条共 8 秒，中位几毫秒，只有一条超过一秒。
* 超过的那一条是核对运行时副本与账本（``tests/test_vendor.py``）：逐个文件算哈希、解析导入，都是计算。估得出要这么久的，把预算写在测试
  旁边，连同估的根据（``@pytest.mark.fail_slow("6s")``），留到三五倍，小于时限。
* 门禁、``just test`` 与 ``just stress`` 不判（``-p no:fail-slow``）：用时随机器忙不忙而变，判了，同一棵树就时红时绿（:ref:`判据只取决于被测的树`）。
  把机器压到两倍满载，那一条要 12 秒，平时 0.2 秒的也过了一秒。预算只说给正看着屏幕的人。
* 预算不代替断言。“最多等几秒”若是答应用的人的事，写成断言；只靠预算，它坏了门禁照样全绿。

红了先单独再跑那一条：回到估的上下，是机器正忙；还差得远，问它在等什么、算什么，确认该这么久才写或改预算，不为消红放宽。怎样估一条测试，
见 touchstone 的 ``playground/touchstone/docs/reading.txt`` 的“估它要多久”。


## 判据只取决于被测的树

审读一条测试时问：机器慢十倍，它会不会在没有缺陷时失败，或者在有缺陷时照样通过？四条规则：

1. 正确的树不因机器慢而失败。时限只防挂住，等的是迟早会发生的持久事实。
2. 先后由事实或闸门建立：协议消息、提交过的状态、测试打开的闸门；不靠 ``sleep``。
3. 断言“没有发生”之前，先等到“已经判过了”这件事：回收器又走了一轮、看到了新的策略，而不是“过了 0.2 秒”。
4. 缺陷只在一段安静的窗口里才现形、又造不出确定的调度时，保留窗口并在旁边写明为什么：它只会漏报，不会误报。

第 4 条的例子是 ``test_interrupt`` 里“没有别的动静时中断要等多久”：2026-12-01 实测，去掉唤醒扩展以后，打印完立刻中断
仍在 0.15 s 生效；只有让 kernel 的事件循环安静 0.5 s，中断才卡满时限。那 0.5 s 就是被测的条件，不是在等别的任务。

不设禁止 ``sleep`` 的守卫：一处 ``sleep`` 是在等别的任务走到某处，还是时长本身就是被测的性质，要读它的上下文才分得出，
这与 Hypermorph 的判断相同。

看板每 2 秒读一轮 cgroup，这个间隔给看的人；测试等读数，等的是几轮。读数间隔由守护者的参数决定、生产默认 2 秒，测试给
短的，规则测试不跟着面向人的节奏走。

偶发照 Hypermorph 的“偶发怎样处置”：先当成产品缺陷去查，不调大时限、不加重试。2026-12-01 只给一两个核跑全量时翻出的
那一条（``!cmd`` 起子进程的格子从这一生的历史里缺席，loommux#005）就是产品缺陷：IPython 在 fork 之前停掉历史线程，
还没写下的输入行被丢下。``just stress`` 就是为了让这类条件常常出现。


## 门禁

门禁是 ``just check``：docparts check 跑代码、测试、地图与文章、文章里的例子、源码包；再跑页面工程的检查与浏览器测试。

门禁专用的 pytest 参数写在 ``[tool.docparts] pytest``，只有 docparts 的测试车道读它：8 个 worker（``-n 8 --dist
worksteal``）、覆盖率与它的门槛。不写进 ``addopts``：那里的参数每一次 pytest 都读，只跑一个文件也会因为覆盖率不够而
失败，单条调试也被分进 worker、``-s`` 看不到输出。``addopts`` 只放每次都该有的（``--tb=short``、``-p no:asyncio``）；守卫由
根 conftest 加载，``strict_markers`` 与线程异常的过滤写在 pytest 配置里。

旅程 ``story/journey.py`` 走一遍约 30 s，带断言，原先不在门禁里，坏了没人知道。它进门禁，成为一条集成测试
（``tests/test_story.py`` 子进程跑它）：IPython 里托管（:doc:`/how-to/host`）、隔着门观察、只有 Bash 的命令行、守护进程被 SIGKILL，
它走的就是这条路。它是一条长路，失败时指不到合同，所以原先只有它走到的几段另有自己的测试（监视出错与取消在
``tests/test_watches.py``，``Workbench`` 托管在 ``tests/test_workbench.py``）。它读项目外的 ``.aktant/vitals_ipython``，以及体征导入的
``.aktant/notifications`` 与 ``projects/shellwork``，这三个目录写进 ``[tool.docparts] inputs``，门禁的指纹才算上它们。旅程同样照上面的规则判：要比闹钟或观察活得久的格子停在旅程打开的门上（与测试的闸门同一个办法），远程观察者
先等到管线停下再起静默闹钟；耗时只说给看的人，只有“至少睡了多久”这样的下界进断言。它在自己的临时目录里走：它最后
断言当前目录里没有多出文件，项目根有覆盖率与别的测试在写。

浏览器测试每条起自己的守护者（``loommux serve --config <临时目录>/.loommux --announce``，配置里 ``port = 0``，``e2e/fixtures.ts``），
由测试的夹具交出地址，8 个 worker 并行。Python 的测试与旅程也一样写临时配置目录（``tests/support/configs.py``）：``serve`` 的值只从
配置目录来，在项目里往上找，找到的是 loommux 自己那一份，开发时常开着它（听 8812；:doc:`config`）。
它们原先共用一个守护者，看板的筛选、自动回收的策略、目录里排第一的 kernel 都是全局的，一条测试的结论取决于别的测试做过
什么（当时有一条为此写着绕开的注释）；拆开以后翻出了一个被别的测试盖住的页面缺陷（loommux#006）。不取“每个
worker 一个守护者”：同一个 worker 里的测试仍然互相影响。

不取“``just check`` 里 docparts check 与页面检查同时跑”：页面检查的 ``vite build`` 写 ``src/loommux/browser``，源码包
车道正读 ``src``。

各平台译本自己的测试（``tests/platforms/macos``）不在门禁里：它们只在那个平台上跑，在装着 loommux 的环境里点名跑，那里没有 testguards。
目录里有自己的 ``pytest.ini``，pytest 从参数往上找配置，先找到它就以那里为根，根 conftest 不加载；Linux 上根 conftest 的 ``collect_ignore``
不收这个目录。门禁里替它们站岗的是按那个平台跑的类型检查（:doc:`platforms` 的“译本跟上原文”）；它们自己的结论来自那个平台上的机器：
macOS 那一套在 CI 的 macOS 26 机器上跑（``.github/workflows/ci.yml``，:doc:`platforms` 的“macOS 的译本”）。

单条时限 60 s，不变：2026-12-01 除旅程以外最慢的一条约 6 s。旅程那一条自己给 270 s（它的子进程 240 s），只防挂住：8 个
worker 争用或只给两个核时它也要走完。

2026-12-01 实测：整个 ``just check`` 从约 207 s（单进程 pytest 127 s、浏览器 1 个 worker 72 s，两段先后）降到 74 s（docparts
check 46 s，其中测试车道带覆盖率；浏览器 27 条 22 s）。``just t`` 单元层 222 条约 5 s；``just test`` 全量约 30～45 s。


## 覆盖率

覆盖率只统计 ``src/loommux``，提供缺失路径的线索；门槛只防它悄悄往下掉。它只在门禁里量（``[tool.docparts] pytest`` 的
``--cov``），平时的 ``just t``、``just test`` 不量。别的平台的那一份（``platforms/macos``、``platforms/windows``）不算：它们在 Linux 上
跑不到，证据在那个平台上自己的测试与按那个平台跑的类型检查（:doc:`platforms` 的“译本跟上原文”），算进来只会把这个数往下拉。

kernel 里的代码（监视、``Outputs``、唤醒、开机文件）在 kernel 进程里跑，测试进程看不见。coverage 的
``patch = ["subprocess"]`` 让子进程也量（经 site-packages 里的 ``a1_coverage.pth``），但 kernel 最后收到的是 SIGKILL，数据来不及
写下；所以测试给 kernel 装一个只给测试用的钩子：``tests/support/kernel_coverage/sitecustomize.py``。量覆盖率时根 conftest 把那个
目录放上 ``PYTHONPATH``，site 处理完 ``.pth`` 再导入它，它在 kernel 里开一个线程，每 0.1 秒把采集器手上的数据写进数据库。
它只认 ``.pth`` 启动的那一份、只在 ipykernel 进程里起：pytest 的 worker、守护进程、命令行都正常退出、自己写下数据，worker 里
还有 pytest-cov 自己的那一份，别的线程去碰它会出错（第一版原型碰了，打出一串“No data was collected”）。不装钩子时，监视、历史、
唤醒三个模块是 0%，合计 85%。

2026-12-01 门禁条件下（8 个 worker、``--cov``）连跑三次：合计 95.54%～95.79%，最多差 7 行，差在 ``in_kernel/history.py`` 与 ``in_kernel/kernels.py``
（SIGKILL 前最后一段写不下）；只给两个核时 96.16%（kernel 活得久，写下的多）。

三处要守住，原型都踩到过：

* ``source`` 写路径（``src/loommux``），不写模块名：kernel 启动处理 ``.pth`` 时，可编辑安装的路径还没加上，按模块名
  量不到。配置交给子进程时路径已经解析成绝对的，kernel 的工作目录在测试的 ``tmp_path`` 里也量得到（实测）。门禁的参数因此写
  不带值的 ``--cov``，照配置量，不写 ``--cov=loommux``。
* 钩子里不调 ``save()``：coverage 7.16 第一次写数据文件时把当时内容的哈希钉进文件名，合并按它去重，之后写进去的被悄悄
  丢掉（实测“Combined 19 files, skipped 85”）。
* 守夜人以 ``python -I -S`` 运行，不处理 ``.pth``，量不到它（``platforms/linux/warden.py`` 量到的只有 kernel 进程里直接调
  ``reap`` 的部分）。

门槛 94：比实测的最低一次低一个半点，留给 SIGKILL 前丢的那几行。去掉钩子时合计 84.64%，门禁以覆盖率不足失败（实测）。

同时跑几个量覆盖率的会话（手动复现时常这样做），各给自己的 ``COVERAGE_FILE``：它们默认共用项目根的数据文件，一个会话开场时
抹掉数据，删掉的是别的会话里 kernel 正在写的库，那边的钩子线程于是抛出异常、打进格子的输出，看上去像被测的代码出了错
（2026-12-01 实测：loommux#008 的一次“复现”就是这样来的）。门禁是单个会话，不会这样。


## 考虑过、因何不取

* **照搬 Hypermorph 的三层，起 loommux 程序的测试也算端到端**：见“三层”。
* **按目录或模块分层**：同一个文件常混层，例如 ``test_kernel`` 里 27 条纯测试加 1 条起工具进程的。
* **用假的 kernel 把集成压成单元**：loommux 的约束来自第三方的真实行为（中断要 9 秒、子壳、心跳、cgroup），假件只能验
  我们自己的假设；协议翻译已经有脱离真 kernel 的 ``test_reader``。
* **包检查加 testmon**：要省的“门禁以分钟计”可以直接消掉；单元层串行 5 秒，按改动选测试省不下什么；testmon 看不见子进程里
  执行的代码，集成测试的选择会漏。
* **抄一份守卫，裁掉用不着的**：裁掉的那一块换成配置就到了同样的地方，抄一份就有了第二份机制。
* **守卫放在 docparts 或 Hypermorph 里**：docparts 的架构说代码与测试的门禁属于项目自己的工具链；Hypermorph 是活对象的
  SDK，测试纪律不是它的事，它的 ``tests/support`` 也不随包发出。
* **pytest-socket**：只管 socket、按标记开关；不按夹具推出层级，不防异常被吞，不分子进程。
* **门禁的参数写进 addopts，或由 just check 设 PYTEST_ADDOPTS**：前者见“门禁”；后者不进 docparts 的指纹，直接跑
  docparts check 留下的“通过”不含门槛，下一次 just check 命中它就不再检查。
* **为了覆盖率在停 kernel 前先优雅关闭**：那是改产品的回收合同。**把 kernel 里的模块排除出覆盖率**：会把实际测过的代码从
  数字里抹掉。
* **调大时限、加重试**：只会让 loommux#005 这样的真缺陷更难翻出来。
* **把 60 秒的时限收紧来发现变慢**：时限到点就打断，机器忙时误伤的是没有变慢的；它也说不出超了多少。


## 借来的

* Hypermorph ``maintenance/testing.rst``：分层与守卫、结论只取决于被测的树、偶发的处置、资源由开它的一方收尾。
* Titus Winters、Tom Manshreck 与 Hyrum Wright 编，《Software Engineering at Google》（2020）第 11 章：test size 与
  test scope。
* coverage.py 文档：``[run] patch`` 的 ``subprocess``，与数据文件的合并。
* pytest-xdist 文档：主控与 worker 的分工。
