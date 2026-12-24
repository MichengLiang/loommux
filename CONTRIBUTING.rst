# 贡献指南

这一篇给改 loommux 的人。loommux 的一次贡献同时维护代码、文档与证据：代码是此刻的样子，设计文档说它为什么是这个形状，
测试与旅程是它守住承诺的证据，三样说的是同一件事。

## 先读什么

第一次来，先照 ``docs/tutorials/first-change.rst`` 走一遍（:ref:`第一次改动：从一行字走到提交之前`），不用先读别的。

要改一个话题时，从下面的表找到它那一行，读那一行指的设计，其余的用到再读。查东西有三处：每一行代码住在哪个包、包之间谁能认识谁，在
:ref:`代码住在哪里：按进程分包，合同守着方向`；每个对象、命令与消息的准确含义，在 :ref:`loommux 规格`；``docs/map.rst`` 是每个文件一段的地图，从源码算出：
职责、导出的名字、依赖的两头与读代码读不出的约束。:ref:`API 参考` 从 docstring 取出全部公开对象。

设计文档按话题分篇：``design.rst`` 是总纲（服务于谁、摩擦、全局的约束、各归其位），它的“推出的形状”末尾按读的顺序列出
各篇。一个话题的理由都在它那一篇里，依次是约束、推出的形状、边界、考虑过、因何不取与借了谁的认识。改一个话题之前读完那一篇；
想推翻一条决定，先看那一篇的“考虑过、因何不取”，免得重走否掉的路；查一条路走没走过而不知道在哪一篇，
``rg`` 搜 ``docs/explanation/``。新的约束、考虑过与边界写进它落实的那一篇，几篇都用到的全局事实才进总纲。

按要改的东西找入口：

.. list-table::
   :header-rows: 1
   :widths: 34 26 40

   * - 要改的
     - 代码
     - 设计
   * - 格子头的语言、旁路消息的格式、交付的上界、Jupyter 消息怎样译成事件、环境变量与固定身份、守护者对外的错误
     - ``contract/``
     - :ref:`格子头：提交与等待写在一起`、:ref:`交付：产出原样，交到读的人眼前那一次有上界`、:ref:`读者把 Jupyter 消息译成事件`、
       :ref:`环境的话：信封、上界与来源`
   * - 一格的输出：分段与图，``Out`` 怎样读回，超了上界怎样省略
     - ``contract/segments.py``、``contract/delivery.py``，写进历史的 ``in_kernel/history.py``，``in_kernel/prelude/outputs.py``
     - :ref:`一格的输出：一串分段，各扇门各取所需`、:ref:`这一生的输出：历史与 Out`
   * - 守护者怎样装配，申请一台、发号、组
     - ``keeper/`` 根上的 ``application.py``、``daemon_object.py``；往下分三组，见 :ref:`keeper 里的三组`
     - :ref:`守护者与它的对象：托管、此刻、读者与监督`
   * - 一台 kernel 此刻的状态与命令，环境的话、信与信箱
     - ``keeper/kernel_object/``
     - :ref:`kernel 对象只放此刻`、:ref:`环境的话：信封、上界与来源`
   * - 拉起、执行、收掉一生：监督与进程
     - ``keeper/life/``；边界本身（cgroup、进程树）在 ``platforms/``
     - :ref:`监督看已经提交的状态`、:ref:`一生一个 cgroup`、:ref:`收掉以前先道别`
   * - 看板、筛选与回收、在场簿
     - ``keeper/housekeeping/``；看板上一台占多少内存、多少 CPU 怎样算，在 ``platforms/`` 每一种边界的 ``usage``
     - :ref:`看板：守护者去问，大家来看`、:ref:`最后操作与回收`、:ref:`在场：有人一直踩，就别收`
   * - 等待、闹钟与醒来那一页
     - ``observer/``
     - :ref:`等待属于观察者`、:ref:`醒来那一页：一行元信息，下面原样`
   * - 对象协议、交回那一页的路由、按住、MCP 门、页面
     - ``door/``、``web/``
     - :ref:`Agent 那扇门与自己的页面`、:ref:`MCP 那扇门：管自己的 kernel，会话记得默认`
   * - kernel 里使用者看不见的水电：记录器、看一眼不改 ``_``、守夜人、中断与回执、环境说话
     - ``in_kernel/``
     - :ref:`这一生的历史`、:ref:`看一眼：不走格子的一扇门`、:ref:`守护者不在了，这一生自己收掉`、:ref:`回执一定发出`
   * - 每个 kernel 生来就有的写法与名字：``watches``、``Out``、``Kernels``、heredoc；想再加一样，先看准入的三条
     - ``in_kernel/prelude/``，一样一个模块；登记在 ``in_kernel/launch.py`` 的清单
     - :ref:`生来就有的能力：prelude`，每一样的理由从那里的“住着哪几样”指过去
   * - 命令行
     - ``cli.py``、``help.json``、``oneshot.json``
     - :ref:`命令行：每一样公共能力一条命令`
   * - 向操作系统要的几样：操作系统的设施（等进程退出、信号、工作目录、kernel 里拉起时的环境与唤醒）与每一生的边界（拉起、收掉、读数、守夜人），
       各自的原文与译本；没有 systemd 用户实例的机器
     - ``platforms/``；在这个文件夹里干活先读它自己的 :ref:`在 platforms 里干活`
     - :ref:`平台：两个方向，各有原文与译本`
   * - 说给用的人的话：整套工具的摘要、每个操作的用法、各门追加的那几句
     - ``__init__.py`` 与 ``cell``、``look``、``wait`` 的 docstring，``cli.py`` 与 ``door/mcp/tools.py`` 的追加段
     - :ref:`说明：一份正文，各扇门各自读`
   * - 日志：记录的形状、事件目录、两种进程的配置、读 kernel 的管道
     - ``contract/logs.py``、``serving.py``、``in_kernel`` 的开机扩展、``keeper`` 里读管道的那一处；事件写在各自发生的地方
     - :ref:`日志：发生过什么，写给看守的人与复盘的人`
   * - 配置目录：往上找 ``.loommux/``、``config.py`` 的设置、``startup/``、``init``、日志的文件出口
     - ``contract/config.py``（设置的声明只在 ``Settings`` 的字段上一处）、``serving.py``、``cli.py`` 读地址的那一处
     - :ref:`配置：往上找最近的 .loommux/`
   * - 守护进程的入口
     - ``serving.py``
     - :ref:`守护者是一个宿主持有的应用`
   * - 发出去的 wheel：运行时副本与账本、构建钩子、第三方依赖的声明
     - ``vendor/``、``scripts/vendor.py``、``hatch_build.py``、``pyproject.toml`` 的 ``dependencies``
     - :ref:`发出去的 wheel：运行时副本随它带走`
   * - 发布：版本、更新记录、建测发的流水线
     - ``pyproject.toml`` 的 ``version``、``CHANGELOG.md``、``.github/workflows/ci.yml``
     - :ref:`发布`
   * - 测试
     - ``tests/``
     - 写一条新的：:ref:`write-a-test::写一条测试`；为什么这样分、这样判：:ref:`loommux 的测试：分几层、怎样判、什么时候跑什么`

代码路径以 ``src/loommux/`` 为基准。新写的代码落在哪个包，问它在哪个进程里跑；几处都照它说话的，进 ``contract``。

## 工作台

在 IPython kernel 里接着干这个项目，kernel 新开或重启以后：

.. code-block:: text

   %run /home/t103o/workbench/projects/loommux/maintenance/workbench.ipy

它重建路径、命令对象与上游订阅。订阅的是 loommux 还在等的上游讨论串：修好以后这里有
东西要删或要改的那几个，每一条为什么在等写在配方里。哪一个有了动静，单元格末尾提醒一行，并指到引用它的地方，所以文档与
代码里引用上游写完整链接。

kernel 里的 ``loommux`` 是守护者启动时留下的那一份，不是正在改的（:ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`），子 kernel 也一样。试改过的代码走新进程
（``just t``、``just check``、``just story``，或 ``just serve`` 另起一个守护进程）。

改好了，要让正跑着的守护者用上：只动了 ``in_kernel/``，``loommux daemon refresh-code``，之后拉起与重启的 kernel 就是新的；动了守护者、门或约定，重启守护者。

## 命令

命令都在 ``justfile``：敲 ``just``，按什么时候用列出来，这里不再抄一份。平时只用两条：改代码中 ``just t``，交付前 ``just check``。

只改了几个字，不用跑一大串。测试文件跟着源码的模块起名，改了 ``observer/page.py``，就跑 ``just t tests/observer/test_page.py``，几秒；没有同名的那一份（``keeper/kernel_object/kernel.py``
照规格的小节分成了几份），跑那一家的目录。只改文章，一条测试都不用跑，``just check`` 也沿用测试上一次的通过。

要加一条测试，照 :ref:`write-a-test::写一条测试` 的五步：放哪里、用哪个夹具、估多久、怎样知道它管用，红了怎么办。测试为什么这样分层、分目录、怎样
判、什么时候跑什么，见 :ref:`loommux 的测试：分几层、怎样判、什么时候跑什么`。门禁专用的 pytest 参数（并行与覆盖率）
写在 ``pyproject.toml`` 的 ``[tool.docparts] pytest``，平时的 pytest 不背它们。包之间的方向由 ``pyproject.toml`` 的
``[tool.importlinter]`` 写成合同，一条测试跑 ``lint-imports``，所以它在门禁里（:ref:`由什么守着`）。

## 写法

文章、问题记录、差距报告与 docstring 都照 docparts 的方言写：井号标题、行内标记紧贴汉字、引用写标题。写法的全文在 docparts 的
阅读文档里（下一节的表），这里只写 loommux 自己的几条。

引用一律写成 reST，检查认得它、quire 的图上连得上它：

* 一节写 ``:ref:``，写它的标题全文，一篇写它的一级标题；标题重名、检查报歧义时，照诊断往上补一级，用 ``::`` 隔开，中间的层不跳过。
* 一个 Python 对象写 py 角色（``:func:``、``:class:``、``:meth:``……），名字写全名或所在模块里的短名。
* 一份问题记录写 ``名字#编号``：``loommux#004``、``Hypermorph#112``；上游的讨论串写完整链接（工作台的订阅凭它找到引用处）。

不写“design.rst 的‘在场’”这种自由文字：它不受检，标题一改就悄悄断了，图上也看不见它。写成 reST，门禁就查它：文档里的 ``:ref:``
由文章检查查，docstring 与注释里的也是，都在 quire 的图上查，要恰好对上一处。

页面工程的 TypeScript 不在图上，只能写文字：注释指向文档时写路径加标题，``docs/explanation/recycling.rst 的“最后操作与回收”``
（标题写全文，或冒号前的那一段），``scripts/page_comments.py`` 核对文件在、标题对得上，``just check`` 每次都跑它；改了标题想当场知道，单独跑
``python scripts/page_comments.py``，不到一秒。
``components/live/`` 是从 Hypermorph 的 registry 拷来的，那里的路径指 Hypermorph 的文档，不在此列。终端的帮助取自 docstring，
原样印出，reST 本来就是给人读的标记，角色与字面量照样读得懂：对象命令（``oneshot.json``）照 Hypermorph 的“说明有结构：切一次，
原样交出”取用，参数投成了选项，字段切走；``cell``、``look``、``wait`` 与程序的帮助（``help.json``）是 docstring 整段，字段在内，
交进去的格子在 IPython 里，Python 的写法在格子里照样用（:ref:`说明：一份正文，各扇门各自读`）。

公开对象（拼进 ``docs/reading.txt`` 与 :ref:`API 参考` 的那些）的 docstring 说给用的人：用的人要知道的那一点直接写出来，不写指向
设计文档的引用。阅读文档上它是一个打不开的名字，拼装会拒绝它。为什么这样设计，写在实现它的那个模块的 docstring 里，或者私有函数
的 docstring 里，维护者读源码时在那里看到，图上也连得上。

注释只写这一行、这几行为什么这样，读代码读不出的那一点。一整个函数、一个模块为什么是这个形状，出处写在它的 docstring 里，用
``:ref:`` 指到设计文档的那一节：引用的主语是包住它的那个容器，quire 也这样记。读代码读不出、又错不得的约束，照 docparts 的约束
写法写：行内的 ``# constraint:``（改了那一行就要重新签收），对象级的 ``:constraint:`` 配一行指向能反驳它的测试
``:constraint-test:``；它们出现在地图上那个文件的约束一栏里。

日志照 :ref:`日志：发生过什么，写给看守的人与复盘的人` 写：先在 ``contract/logs.py`` 的事件目录里登记事件（名、级别、一句话、字段），再在事情发生的地方
``logs.event(…)``，测试用 ``caplog`` 核对。不记格子的源码与输出（它们在这一生的历史里）；记录按 kernel、拉起、票号与门组织，
不按调用方（业务里的单位是 kernel；连接的署名是留着的关联位，见 :ref:`日志：发生过什么，写给看守的人与复盘的人` 的“记下调用方”）。
笼统的 ``except Exception`` 要么交回调用方，要么写日志，不悄悄吞掉。

## 工具链的说明书

loommux 站在几件工作区的工具上。各自的用法只在它们自己的阅读文档里写一份；要用哪件，就读哪一份：

.. list-table::
   :header-rows: 1
   :widths: 28 42 30

   * - 要做的事
     - 读
     - 工具
   * - 跑门禁，刷新地图与阅读文档
     - ``/home/t103o/workbench/projects/docparts/docs/reading.txt``
     - docparts
   * - 写文章、docstring 与阅读文档的配方
     - ``/home/t103o/workbench/projects/docparts/docs/reading-writing.txt``
     - docparts
   * - 开一份问题记录，或给别的项目寄一份
     - ``/home/t103o/workbench/projects/docparts/docs/reading-issues.txt``
     - docparts 的问题簿
   * - 写差距报告、补一条差距
     - ``/home/t103o/workbench/projects/docparts/docs/reading-gaps.txt``
     - docparts 的差距报告
   * - 手头一件事要读几篇里的几节，临时拼成一页
     - ``/home/t103o/workbench/projects/docparts/docs/reading-assemble.txt``
     - docparts 的 ``assemble``
   * - 把仓库投影成一张图，用 SPARQL 查
     - ``/home/t103o/workbench/projects/quire/docs/reading.txt``
     - quire（书帖）
   * - 测试的分层守卫与资源守卫
     - ``/home/t103o/workbench/projects/testguards/docs/reading.txt``
     - testguards
   * - 包之间的方向写成合同
     - https://import-linter.readthedocs.io/en/stable/
     - import-linter
   * - 活对象、Runtime、客户端、门与 MCP 投影：loommux 站在它上面
     - ``/home/t103o/workbench/playground/Hypermorph/docs/reading.txt``
     - Hypermorph
   * - 一次工作的桌子，怎样把一件交给分身或内置 Agent
     - ``/home/t103o/workbench/playground2/blackboard/docs/reading-hora-terra.txt``
     - blackboard 的 Hora
   * - 提交：``shellwork.git_commit``
     - ``/home/t103o/workbench/projects/shellwork/IPYTHON.md`` 的“把改好的文件交进 git”一节
     - shellwork

## 用图查交叉信息

项目根的 ``.quire/config.toml`` 把 loommux 投影成一张 RDF 1.2 的图：Python 前端读代码与 docstring，reST 前端读文档与问题记录，
每个模块、类、函数与每一节都是一个容器，导入、调用、引用都是图上的边，边上记着写在哪一个文件的哪一行。代码、测试与文档在同一张图上
互相指着，跨几种文字的问题就是一条 SPARQL。词与查询的写法见 quire 的阅读文档；下面几条是在这个项目上常问的。

先投影，装进 pyoxigraph：

.. doctest::

   >>> from quire.repository import project_repository
   >>> graph = project_repository(".", cache=False).store()
   >>> PREFIX = """
   ... PREFIX cm: <https://example.org/container-model#>
   ... PREFIX rst: <https://example.org/docparts/rest#>
   ... PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
   ... PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
   ... """
   >>> def rows(query):
   ...     result = graph.query(PREFIX + query)
   ...     names = [variable.value for variable in result.variables]
   ...     return [tuple(row[name].value for name in names) for row in result]

改一节设计之前，先问谁指着它：改了它，这些地方都要再读一遍。

.. doctest::

   >>> pointing = rows("""SELECT DISTINCT ?file ?line WHERE {
   ...   ?section rdfs:label "等待属于观察者" .
   ...   ?occurrence rdf:reifies <<( ?from ?relation ?section )>> ; cm:file ?file ; cm:startLine ?line .
   ... }""")
   >>> bool(pointing)
   True

下面这一条是不变量，答案应当是空的；不空时，交回的就是工作单。

spec 的每一节是一份承诺，每一份都有测试指着它，或指着它下面的某一节（测试模块的 docstring 末尾写“证明的规格”）。
指着一节就要真的证明它：写之前读那一节，逐条找到断言它的测试；找不到的是缺口，补测试，不是补引用。

先找出被测试指着的那些节，再减掉包含它们的。写成逐节去问（``FILTER NOT EXISTS`` 里先走 ``cm:contains*``）答案相同，却要近一分钟。

.. doctest::

   >>> rows("""SELECT ?promise WHERE {
   ...   ?section a rst:Section ; cm:file "docs/reference/spec.rst" ; rdfs:label ?promise .
   ...   MINUS {
   ...     { SELECT DISTINCT ?covered WHERE {
   ...         ?occurrence rdf:reifies <<( ?test ?relation ?covered )>> ; cm:file ?file .
   ...         ?covered cm:file "docs/reference/spec.rst" .
   ...         FILTER(STRSTARTS(?file, "tests/")) } }
   ...     ?section cm:contains* ?covered .
   ...   }
   ... } ORDER BY ?promise""")
   []

图是派生物：源码与文档才是真值，图随时重投（不给 ``cache=False`` 时结果落在 ``.quire/cache/``，被 git 忽略）。

## 项目的记忆按时态分

一样东西会不会随时间变，决定它住在哪里；一个位置只放一种时态，同一件事不写两份。分法与理由见 docparts 的
``docs/explanation/tenses.rst``，本项目照它：

.. list-table::
   :header-rows: 1
   :widths: 30 50 20

   * - 位置
     - 放什么
     - 寿命
   * - 设计文档（``docs/explanation/`` 与参考、操作指南）
     - 应然：东西应该长什么样、为什么，考虑过、因何不取；不写进度
     - 随设计
   * - 代码、测试与旅程
     - 实然：此刻的样子，测试与旅程是它的证据
     - 随代码
   * - 本指南与 ``maintenance/``
     - 在这里怎样干活
     - 随项目
   * - ``docs/gaps/``
     - 应然与实然之差：一次勘察写下差在哪，补上一条删一条
     - 补完删掉
   * - ``docs/issues/``
     - 一件报来的事，带着复现与“修复要守住的”
     - 解决、不做或重复时关闭
   * - ``spikes/``
     - 为一个设计决定先拿事实的实验：探针与一份 ``REPORT.md``（问题、跑法、数字、对设计意味着什么），证据在它的 ``evidence/``；
       只观察，不改项目的代码。设计文档与问题记录引用报告；探针过 Ruff 与 BasedPyright，保持能重跑
     - 留着：依赖或宿主换了版本时重量一遍，结论变了改报告
   * - git
     - 发生过什么、为什么那样改：提交正文
     - 永久
   * - ``tmp/``
     - 工作中的中间产物：实验、复现、伙伴的委托目录
     - 用完就删；已提交的文字不指向它

## 提交

一个工作包一个提交。提交是给这份改动一个号，别人才指得着它；它站不站得住，是交付前 ``just check`` 回答的事（:ref:`谁在什么时候要测试的回答`）。所以提交不等
门禁：改了什么、可能碰坏什么，动手的人最清楚，跑答得出它的那几条。收桌、推送、发布之前，整个验收一遍。提交只含可以明确归属这一包的路径（``git commit --only -- <路径>``，
新文件先跟踪；工作区的 kernel 里用 ``shellwork.git_commit(路径, 说明)``）。标题概括动作与对象；正文写触发它的使用过程或失败、采用的设计与它依赖的条件、同步了哪些调用方与文档、实际跑了
哪些验证与结果，没跑的也写明。

一个工作包完成时确认：

* 源码与说明独立解释得了行为与依据；引用都写成 reST，公开对象的 docstring 只说给用的人。
* 回归覆盖触发条件；新写或改过的测试，结论只取决于被测的树（:ref:`loommux 的测试：分几层、怎样判、什么时候跑什么`）。
* 设计文档与代码一致；补上的差距已从差距报告里删掉。
* 改过的生成物（命令行的、页面的类型与类的描述）已经用 ``just generated`` 重写；地图与阅读文档由 ``just check`` 重拼，重拼出来的改动一起提交。
* 进程、连接与临时服务都收了，``tmp/`` 里自己建的东西已删。

## 页面工程

页面工程在 ``src/loommux/web``，是项目根 pnpm 工作区里的一个包，锁文件在项目根。``just web`` 建一条符号链接
``web/hypermorph`` 指向已安装的 hypermorph 包里的 ``javascript/``（``@hypermorph/view``、``@hypermorph/state`` 与渲染组件的
registry 随包分发、不在 npm 上），安装锁定的依赖，再构建。

pnpm 用工作台里 PATH 上的那一个，``package.json`` 不写版本：升级在工作台做一次，各个项目就都换了。大版本之间 ``node_modules`` 的存储不同，
跨大版本以后第一次 ``pnpm install`` 会重建它，锁不变。CI 的机器上没有这个 pnpm，大版本写在 ``.github/workflows/ci.yml`` 的
``pnpm/action-setup``，工作台换大版本时一起改。

工具链与测试放在哪里照 showhouse：开发服务器、构建、lint、格式与逻辑的测试都经 Vite+ 的 ``vp`` 进，它们的规则在拷来的 ``toolchain.ts``，
``vite.config.ts`` 引用它，再接上这里多出来的（SDK 组件的副本与构建产物不归 lint 与格式管）。``vite`` 与 ``vite-plus`` 的版本写在项目根
``pnpm-workspace.yaml`` 的 ``catalog``，升级时两样一起动。

.. code-block:: sh

   # 在 src/loommux/web 执行
   pnpm gate            # 页面工程的门禁，just check 里“页面”那一份：下面几样（除了 e2e:daemon）加类型、查重、无用代码与副本核对
   pnpm lint            # vp lint
   pnpm format          # vp fmt --check；要它改写，pnpm exec vp fmt
   pnpm test            # 逻辑的测试：tests/ 下的 *.test.ts，目录照被测的文件排，test 与 expect 从 vite-plus/test 取
   pnpm e2e             # 构建，再跑对着假守护者的浏览器测试：e2e/*.spec.ts，test 与 expect 从 ./test 导入
   pnpm e2e:daemon      # 构建，再跑接真守护进程的那几条：e2e-daemon/*.spec.ts；just check 里“页面接守护者”那一份

一条测试放哪一层：给它数据、看它交回什么就能判断的，写进 ``tests/``；要浏览器把页面画出来才看得到的，写进 ``e2e/``
（showhouse 的 ``docs/how-to/add-a-gate.rst``）；句子里有守护者自己的判断（收不收、算谁在用、一格怎样执行），写进 ``e2e-daemon/``。
``e2e/`` 的用例拿到 ``keeper``，在 Hypermorph 的假后端里扮守护者：``keeper.kernel('描述')`` 开一台，``.run(源码, 输出)`` 交一格并跑完，
``.begin``、``.write``、``.end`` 让它停在半路；页面要的、用例没有给的，用例结束时红。``e2e-daemon/`` 的用例拿到 ``daemon``，每条起自己的一个，
停得了也重启得了。两边都接着拷来的 ``e2e/browser-test.ts``：每条结束时核对页面上没有程序错误、没有向自己的服务以外发请求。为什么这样分，
见 :ref:`页面的测试：给定状态的，与接守护者的`；门禁的通过怎样记、Vite+ 的任务缓存在这里为什么不开，见那一篇的
“通过各记各的”。

改页面时用上了 Hypermorph 的 JavaScript 里新添的东西，同一个提交里把副本也跟上（``python scripts/vendor.py sync``）：CI 建页面时链接指着
``vendor/hypermorph/javascript``，工作台里指着 Hypermorph 的源码，副本旧了，这边全绿，推上去才红。

壳、设置页与几件原子拷自 ``projects/showhouse``，渲染组件（``components/live/``）拷自 SDK 的 registry；来源与每个副本的哈希记在
``web/vendored.json``。有意保留的本地差异登记在它的 ``modified``，附理由。来源修了缺陷、提交以后再同步：

.. code-block:: sh

   # 在 src/loommux/web 执行
   node scripts/vendor.mjs . --commit <showhouse 的提交>   # 壳跟到来源的这个提交；SDK 的组件按当前装着的包同步
   node scripts/vendor.mjs . --check                       # 离线核对副本与账本一致（just check 里也跑）

公共壳的缺陷回 showhouse 修，SDK 渲染组件的缺陷回 Hypermorph 修，不在副本里改。同步合同见
``projects/showhouse/bookshelf/books/02-showhouse-design/parts/060-docs-and-sync/020-vendoring.adoc``。

## 运行时副本

发出去的 wheel 带着 Hypermorph、书帖的 reST 读者、圈点与 shellwork 的副本（``vendor/``，:ref:`发出去的 wheel：运行时副本随它带走`）；工作台里用的是活的上游
（依赖组 ``workbench``），副本只由构建钩子 ``hatch_build.py`` 放进真正的 wheel。来源、提交、每个文件的哈希与副本要的第三方依赖记在
``vendor/vendored.json``：

.. code-block:: sh

   python scripts/vendor.py sync                       # 每个来源各跟到自己仓库的 HEAD，重写 vendor/ 与账本
   python scripts/vendor.py sync --commit quire=…      # 某个来源跟到指定的提交
   python scripts/vendor.py check                      # 离线核对副本与账本一致、副本之间的导入落在副本里（门禁与 CI 里都跑）
   python scripts/vendor.py verify                     # 从账本的提交重新推出副本，与账本比（要上游的仓库）

什么时候同步：门禁里的冒烟（``tests/journeys/test_wheel.py``）把发出去的 wheel 装进全新的环境，起守护进程、交一格；工作台里的 loommux
用上了上游新的东西、副本还没跟上时，它先报出来，这时同步一次。同步单独成一个提交，说明写上游各到了哪个提交；账本的 ``requires``
变了，照它改 ``pyproject.toml`` 的 ``dependencies``（门禁核对副本要的每一条原样在声明里）。副本里不改：缺陷回上游修，修好、提交以后
再同步。

## 发布

发到 PyPI 的是 CI 建、在 macOS 与 Linux 上测过的那一份：推 ``v<版本>`` 标签时，``.github/workflows/ci.yml`` 在同一次 run 里建页面与分发物、
核对副本、跑 macOS 的测试，再把同一份装到 Linux 上走一遍（:ref:`验收：装好的那一份真的用得了`），两边都绿才把这一份 ``dist/`` 上传到 PyPI（仓库 secret ``PYPI_API_TOKEN``，环境 ``pypi``），最后从 ``CHANGELOG.md``
摘这一版的说明建 GitHub Release。页面在那里对着副本里的 JavaScript 建，与 wheel 里的 Hypermorph 是同一个提交；工作台里 ``just web``
对着活的上游建，两边可能不是同一份，所以不从工作台发。PyPI 上的版本撤不回：同一个版本号只能上传一次，有错只能发下一个。

#. ``pyproject.toml`` 的 ``version`` 改成要发的版本；``CHANGELOG.md`` 加 ``## [<版本>] - <日期>`` 一节，写对用的人的变化，末尾的比较链接
   跟上。没有这一节，建 GitHub Release 的那一步停下。
#. workbench 根 ``uv lock``：版本变了，锁跟着变；在根仓库单独提交 ``uv.lock``（``git commit --only -- uv.lock``）。
#. 提交，``just check`` 全绿以后推 main，等这次 run 的 ``macos`` 与 ``linux`` 两个 job 绿。
#. 打标签、推送（``git tag -a v<版本> -m …``、``git push origin v<版本>``），看这次 run 的 ``publish`` 与 ``release`` 两个 job 绿。
#. 从 PyPI 装进工作台之外的全新环境，验收一遍：

   .. code-block:: sh

      uv venv --no-project --python 3.13 /tmp/loommux-accept
      uv pip install --refresh-package loommux --python /tmp/loommux-accept/bin/python loommux==<版本>
      /tmp/loommux-accept/bin/python scripts/accept.py --page

   ``publish`` 绿了以后，uv 还可能有几十秒说没有这一版：它读的是 JSON 那份索引，比网页晚。隔一会儿再装。

### 验收：装好的那一份真的用得了

``scripts/accept.py`` 用哪个环境的解释器跑，验的就是那个环境里装着的 loommux，不论它从 wheel 还是 PyPI 来：随包的副本都出自这个环境，守护进程起得来，
领一台 kernel，交一格，回收时连逃出进程组的后代一起收掉，守护进程停得下来；写 ``--page`` 时页面也要打得开，写 ``--boundary`` 时用那一种边界。它只用标准库，
环境里的 ``LOOMMUX_*`` 自己去掉：kernel 继承的 ``LOOMMUX_URL`` 指着工作台的守护者，命令行先认它，验收的 kernel 就建到了工作台上（发 0.9.1 时撞上过）。

走法只有这一份，三处用它：门禁的冒烟（``tests/journeys/test_wheel.py``，离线建、离线装）、CI 的 ``linux``（两种边界各一遍）、发布的最后一步。

## 环境

loommux 是 workbench uv 工作区的成员，用共享的环境；依赖变了，在 workbench 根 ``uv sync --all-packages``。kernel 用
守护者的解释器启动（它要有 ``os.pidfd_open``），默认经 ``systemd-run --user --scope``，要 systemd 用户实例在运行（cgroup v2）；没有用户实例的 Linux
在 ``.loommux/config.py`` 里写 ``boundary = "process_tree"``。主场景是 Linux（WSL2）；macOS 有译本，Windows 留了口，碰操作系统的代码住在 ``platforms/``
（:ref:`平台：两个方向，各有原文与译本`，文件夹自己的做法在 :ref:`在 platforms 里干活`）。
macOS 的译本自己的测试在 macOS 上、装着 loommux、pytest 与 pytest-timeout 的环境里点名跑：``pytest tests/platforms/macos``。
CI（``.github/workflows/ci.yml``）在 GitHub 托管的 macOS 26 机器上，每次推到 main 与每个拉取请求都这样跑一遍：从仓库建页面（链接指向
副本里的 ``vendor/hypermorph/javascript``）与分发物，装进全新的环境，核对副本与账本，再跑；同一份分发物接着在 Ubuntu 26.04 的机器上验收；推 ``v<版本>`` 标签时
接着发布（:ref:`发布`）。

## 仓库

loommux 有自己的 git 仓库，提交、门禁与历史都在这里；在这个项目上干活只管这一个仓库。外层的 workbench 仓库也收着这个目录的文件，那是整个工作区的远程备份，
收尾时不去那里提交；只有发版时例外，那里的 ``uv.lock`` 要跟上（:ref:`发布`）。
