# 代码住在哪里：按进程分包，合同守着方向

:ref:`loommux 的设计：为什么是这个形状` 推出了 loommux 的形状：观察者、守护者与 kernel 三个地方，加上守护者对外的门。这一篇往下推一层：每一行代码
住在哪个包里，包与包之间谁能认识谁，由什么检查守着。


## 服务于谁

* 接手的维护者，人与 Agent：改一处时要知道它在哪个进程里跑、开机花多少、能碰什么、牵到谁；新写的代码要一眼知道落在哪。
* 按路径分类的工具：``rg`` 的命中、``git log -- 路径``、pytest 选文件、覆盖率、import-linter 与 quire 的图都把路径当作第一个分类。
  文件树分对了，这些工具不用另外配置就按系统的分区工作。


## 约束

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - 事实
     - 对代码组织的约束
   * - 代码在不同的进程里跑：守护者进程（对象、监督、进程、cgroup，连同对外的门）；每个 kernel 进程（以 ``--ext`` 加载的 IPython 扩展）；
       命令行进程；观察者在任何一个进程里（IPython、门里、MCP 里），只握对象句柄（:ref:`等待属于观察者`）
     - 一个模块在哪个进程里跑，决定它能碰什么状态、开机花多少；路径要说出这一点
   * - kernel 开机有预算：kernel 里的扩展实测 64 毫秒，Hypermorph 的客户端 166 毫秒，所以 ``Kernels`` 推迟到第一次用（:ref:`约束 <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪::约束>`）。
       命令行一次调用只许加载标准库与 Hypermorph 的一次性运行器（loommux#002）
     - kernel 里与命令行里的代码不认识守护者一侧的模块；开机实际加载了什么另有运行时的检查
   * - 几样东西被几处照同一份说话：格子头的语言（kernel 里化掉，kernel 对象、观察者、命令行各读一部分）；旁路消息的线路格式（kernel 发，
       守护者的读者解）；Jupyter 消息到事件的翻译（守护者的读者与 kernel 里的记录器用同一条，:ref:`约束 <这一生的输出：历史与 Out::约束>`）；交付的上界；
       环境变量与固定身份；守护者对外的公开错误（kernel 里的 ``Kernels`` 凭它们还原远端的拒绝）
     - 它们各有一份，住在几处都能导入、又不带任何一处依赖的地方
   * - Python 导入子模块时，把它设成父包的同名属性（:ref:`约束 <守护者与它的对象：托管、此刻、读者与监督::约束>`）
     - 包名不与公开名字同名：不叫 ``daemon``、``cell``、``look``、``wait``、``notify``、``speaker``
   * - 导入一个子模块之前先执行它的每一级父包
     - 包根与子包的 ``__init__`` 只是目录：不导入别的模块，公开名字用到时才加载（Hypermorph 的“导入：包根是目录”）
   * - 一个模块“认识谁”与“开机加载了什么”是两个事实。函数里推迟的导入、``TYPE_CHECKING`` 里的导入也是认识：类型就是知识；
       推迟导入正是为开机预算写的
     - 认识谁由静态的 import 图检查，加载了什么在新进程里导入以后看 ``sys.modules``，两道检查各管一个事实
   * - 文件里各块只经窄接线相连、改动的理由各不相同时，它们挤在一个文件里，路径说不出改的是哪一块，搜索命中也分不开
     - 一个文件回答一个问题；拆的依据是变化的理由与依赖，不是行数
   * - 向操作系统要的设施随平台而变，而 loommux 按 Linux 的形状设计（loommux#029）
     - 碰操作系统的代码只住在一个子包里，Linux 一份原文，别的平台各一份译本（:ref:`平台：两个方向，各有原文与译本`）


## 推出的形状

包按“在哪个进程里跑”分，包名就是 :ref:`loommux 的设计：为什么是这个形状` 里那个地方的名字：

.. code-block:: text

   loommux/
       __init__.py、__init__.pyi   公开名字的目录：名字只写在存根里，lazy_loader 按它在用到时加载
       __main__.py、cli.py         命令行这位信使
       serving.py                  守护进程的入口：唯一同时认识守护者与门的装配处
       contract/                   几处照同一份说话的约定
       keeper/                     守护者：装配（application.py）与 daemon 对象（daemon_object.py），下面三组（见“keeper 里的三组”）
           life/                   一台 kernel 的一生：监督、进程、读者、kernel 用的那一份代码
           housekeeping/           看着大家、收没人用的：看板与读数、筛选、回收、在场簿
           kernel_object/          kernel 对象：此刻的状态，与它的几本账（环境的话、睡过的觉）
       observer/                   观察者的等与醒来那一页
       door/                       门：对象协议、页面、三条交回那一页的路由、按住、MCP 门
       in_kernel/                  kernel 里的入口（launch.py）与使用者看不见的水电，各是一个 IPython 扩展：记录器、守夜人、补回执、环境说话
           prelude/                使用者写格子时直接碰的、生来就有的能力，一样一个扩展：watches、Out、Kernels、heredoc
       platforms/                  向操作系统要的几样：Linux 的原文与各平台的译本，守护者与 kernel 里的代码经它碰操作系统
       web/、browser/              页面工程与它的构建产物

几个名字的来历：

``loommux``
   项目、包、命令行的名字，也是它在几处公共命名空间里的前缀。环境变量、HTTP 头、Jupyter 的消息类型与 MIME 类型都是一台机器上
   各家共用的平铺命名空间，前缀说的是“这是谁家的”，后面那一段说它是什么：

   * ``LOOMMUX_URL`` 是守护者的地址；``LOOMMUX_KERNEL`` 是这一生的完整名字。后者不叫 ``LOOMMUX_NAME``：这一生派生的进程都继承它，
     读的人看到的会是“loommux 的名字”，它说的却是“我在哪台 kernel 里”。``LOOMMUX_LOG_FD``、``LOOMMUX_LOG_LEVEL`` 是日志的管道与级别。
   * 门交回一页时带 ``Loommux-Slot``、``Loommux-Ticket``、``Loommux-Reason``，不带 ``X-``：RFC 6648 起新的头不再用这个前缀，它说的
     “试验中、以后会换名”在这里不成立。
   * 监视的旁路消息是 ``application/vnd.loommux.watch+json``（RFC 6838 的厂商树）：四种消息说的都是一个监视的登记、提醒、取消与结束。
     监视发布输出时用的父消息类型是 ``loommux_watch``。
   * 环境的话的 ``application/vnd.workbench.notice`` 是工作区的约定（家在 workbench 的 ``.aktant/notifications/docs/design.md``），
     体征、伙伴的钟声、上游订阅与 shellwork 都照它说，不带产品名。

   名字说它是什么。这个项目重构时在 ``poc/kernel-wait`` 另开一处写成，那时用过代号 kernel-wait；代号不留，意思本来就是“等一个
   kernel”的，照意思这么叫。问题记录是快照，里面的 kernel-wait 说的是写下它的那个时候。
``keeper``
   守护者。公开的应用叫 ``loommux.daemon``，它打开的对象叫 ``Daemon``，包若也叫 ``daemon`` 就会盖掉那个应用；代码里本来就管
   守护者叫 keeper（``keeper/application.py`` 里打开 daemon 对象的那个变量、测试里托管守护者的 ``keepers.py``）。
``in_kernel``
   这些模块的说明本来就以“kernel 里：”开头。
``prelude``
   不用导入就在手边的那一组，Haskell 与 Rust 都这样叫（:ref:`生来就有的能力：prelude`）。不叫 ``builtins``：那是 Python 一个模块的名字。
``contract``
   约定。准入只看一条：至少两处照它说话。它只依赖标准库与几个纯库（tiktoken；IPython 只在用到的那一刻导入），所以每一处都能导入它，
   导入它不带进任何一处的依赖。不叫 ``shared`` 或 ``common``：那样的名字预测不了内容，什么都放得进去；也不叫 ``protocol``：
   Hypermorph 有一个同名的包，说的是状态的线上合同。
``platforms``
   各平台。Linux 也在里面，它是原文，所以不叫 ``compat`` 或 ``ports``。问平台的两个模块照用它的那一处起名：``platforms.keeper`` 给守护者进程，
   ``platforms.in_kernel`` 给 kernel 进程（:ref:`平台：两个方向，各有原文与译本`）。

包之间的方向：

.. code-block:: text

   __main__ → cli ⇢ serving → door → keeper | observer | in_kernel → platforms | contract

``cli ⇢ serving`` 只有 ``serve`` 一条：这个子命令把进程交给守护进程的入口，其余每条命令都是一次 HTTP 请求。``keeper``、``observer``
与 ``in_kernel`` 互不认识：观察者只握句柄，守护者里没有等（:ref:`等待属于观察者`）；kernel 里的代码是守护者的客户端，
经 HTTP 说话。守护者也不认识门：门由宿主开（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`），``daemon(mcp=…)``
收的是守护者自己声明的协议（有 ``serving(runtime)`` 的东西），MCP 门满足它。
``platforms`` 与 ``contract`` 同在最底下、互不相识：一个装几处照同一份说话的约定，一个装操作系统；平台不写日志，日志由调用它的一方记。
观察者不碰操作系统，不认识 ``platforms``。

### keeper 里的三组

守护者一家有十六个模块、二十几个测试文件，平铺着，路径说得出“是守护者的”，说不出哪几个是一伙的：要改回收的人，得先把十六个名字读一遍。分成三组，照的是它们之间本来就有的方向，
只往下，没有一处往回（2026-12-25 用 import-linter 在平铺的代码上先跑过，一次就成立）：

.. code-block:: text

   application → daemon_object → life → housekeeping → kernel_object

* ``kernel_object`` 在最下面：对象只放此刻，不认识谁来改它、谁来看它（:ref:`kernel 对象只放此刻`）。
* ``housekeeping`` 照对象的状态成行、挑选、决定收谁（:ref:`看板与回收：最后操作、在场与组`）；进程怎样起、怎样收，它不认识。
* ``life`` 拉起、执行、收掉一生，把结论提交回对象（:ref:`kernel 的一生：拉起、边界与收尾`）；它往看板的读数里登记这一生的边界，所以在看板上面。
* ``daemon_object`` 申请与回收，``application`` 打开它、把三组装起来，两个都平铺在 ``keeper/`` 下：它们说的是整个守护者。

该不该在一个包里再分一层，看两样：说得出每一组回答什么问题，组与组之间有一个方向可以写成合同。有方向，分了以后路径就多说一句真话，合同替它守着；没有方向，
分组只是把名字换个地方摆，过一阵又混了。``in_kernel/`` 平铺着的那些照这两样看就不分：每个文件是一个独立的 IPython 扩展，几乎互不导入，十六个名字本身就是一张清单。
它里面的 ``prelude/`` 分得出来，也是因为有方向（:ref:`能力认识水电，水电不认识能力`）。文件长不是理由：拆的依据是变化的理由与依赖，不是行数。

``tests/`` 下照着分（:ref:`目录：坏了该去改谁`）。

### 一个文件回答一个问题

包里的一个文件回答一个问题。几处不是平铺得下的：kernel 对象的取值类型与几个 TypedDict 自成一个文件，筛选、在场簿、看板为类型
导入它，不必带上 kernel 对象与它读历史库用的 IPython；守护者的装配、daemon 对象、每个 kernel 的监督、看板读数的来源各一个文件；
观察者的等、唤醒条件与醒来那一页的画法各一个文件；MCP 门的会话登记与工具表各一个文件；格子头与旁路消息的约定在 ``contract``，
它们在 kernel 里执行的那一半在 ``in_kernel``；环境的话归哪一格、带到哪一格、越没越上界，
规则自成一个文件（``kernel_object/notices.py``），kernel 对象照它说的写状态，所以不起 Runtime 也问得到它。
日志也是这样分的（:ref:`日志：发生过什么，写给看守的人与复盘的人`）：一条记录的形状、事件目录与两种写法在 ``contract``，守护者、kernel 里与守护者读 kernel 管道的那一处
都照它说话；守护进程的出口在 ``serving`` 配，kernel 进程的在 ``in_kernel`` 的开机扩展里配，读 kernel 管道、把它的记录汇进来的在
``keeper``；每个包在自己的事情发生处写事件。
配置目录也是（:ref:`配置：往上找最近的 .loommux/`）：往上找、``config.py`` 的设置与 ``init`` 在 ``contract``（``config.py``），因为 ``serving`` 读全部、命令行读
地址，两处照它说话，命令行的入口又只导入轻的东西；读完以后拼成守护者的参数、配好两个日志出口，在 ``serving``。


## 由什么守着

方向写成 import-linter 的合同，在 ``pyproject.toml`` 的 ``[tool.importlinter]`` 里，``include_external_packages = true``，
``TYPE_CHECKING`` 里的导入照算：

* 分层（``exhaustive``）：上面那条方向，``keeper | observer | in_kernel`` 是互相独立的一层。根上新加一个平铺的模块，没有写进层，
  合同就不成立。
* 禁止：命令行除 ``serve`` 那一条以外不认识 ``serving``、``door``、``keeper``、``observer``、``in_kernel``；入口与门不认识
  ``in_kernel``（kernel 里的代码只经 ``--ext`` 与公开名字用到）；``contract`` 不碰 anyio、Hypermorph、jupyter_client、ipykernel、
  门的那几个库与 psutil；``observer`` 不碰 jupyter_client、ipykernel 与门的库；``keeper`` 不直接用门的库；``in_kernel`` 不碰门的库与 psutil。
  ``platforms`` 不碰 anyio、Hypermorph、Jupyter 的库、门的库与 ``contract``；它 kernel 那一侧（``platforms.in_kernel`` 与各平台的
  ``in_kernel``）只用标准库；``in_kernel`` 不认识它守护者那一侧；观察者、门与命令行不认识它。``in_kernel`` 里平铺的不认识 ``prelude``
  （:ref:`能力认识水电，水电不认识能力`）。
* 守护者一家里面再有一份分层（``exhaustive``）：:ref:`keeper 里的三组` 的那条方向。``keeper/`` 下新加一个平铺的模块，没有写进层，合同就不成立：
  它属于哪一组，是加它的人要回答的第一个问题。
* 兄弟之间不成环（``acyclic_siblings``）。

一条测试跑 ``lint-imports``，于是它在门禁里。另有几条只有运行起来才看得见的：

* 开机加载的边界：命令行、kernel 里的扩展、包根各在新进程里导入，断言 ``sys.modules`` 里没有哪些模块。静态的合同分不出模块顶层与
  函数里面的导入，这张表分得出。
* ``in_kernel/launch.py`` 的清单、``in_kernel`` 里定义了 ``load_ipython_extension`` 的模块，两份相等：新写一个扩展忘了登记，或登记了一个
  不存在的，当场失败。
* 公开名字只在存根里写一次，不与子模块撞名，每一个都取得到。

还有一道不是 import 图看得见的：basedpyright 按每个平台各跑一遍。按 Linux 的是门禁的类型检查车道（``pyproject.toml`` 写明
``pythonPlatform = "Linux"``），别的平台由 ``tests/repository/test_platforms.py`` 照同一份设置换上那个平台跑，连同那个平台自己的测试，现在是 Darwin
与 Windows。
每个平台的那一份声明成接口的实现，哪一份漏了接口里的一项，或者核心代码用了只有某个平台才有的接口，Linux 上的门禁就不过
（:ref:`平台：两个方向，各有原文与译本` 的“译本跟上原文”）。


## 每个文件归哪里，不手写清单

每个包的说明写它是哪个地方、准入什么；每个文件的说明写它回答的问题。哪个文件在哪个包、它认识谁、谁认识它，由
``docs/map.rst`` 从源码算出，方向以合同为准。:ref:`loommux 的设计：为什么是这个形状` 只画几个地方与它们之间的箭头，不列文件：手写的清单没有检查守着，
会悄悄地与代码对不上。


## 考虑过、因何不取

仍然平铺，只加合同
   方向守得住，路径仍说不出归属；合同里要逐个列模块，等于把手写的清单搬进配置。
照三个地方分包，门归观察者
   门要碰在场簿的消息、带着 fastapi，观察者却要能进 kernel：两者能碰的不一样，放在一起，分层就说不清。
按功能分（history、presence、waiting……）
   一个功能横跨几个进程：kernel 对象在守护者里，``Kernels`` 在 kernel 里，记录器在 kernel 里、翻历史在守护者里。同一个包里混着
   kernel 开机的代码与守护者的代码，从路径推不出它能依赖什么。
不设约定层，约定归各自的主人
   kernel 对象、记录器与环境说话都用交付的上界，记录器与读者用同一条翻译；约定归哪一处，另外两处就得认识它，
   守护者、观察者与 kernel 里就不再互不认识。
约定平铺在包根上
   包根既是公开名字的目录，又成了最底的一层，分层说不清；导入一个约定还要先执行包根。
守护者的包叫 ``daemon_side``，与 ``kernel_side`` 成对
   起初的理由是代码与命令行一律管守护者叫 daemon，再引入一个英文词是名位之失。可代码里本来就管守护者叫 keeper；
   包名与设计文档的名词一一对应（观察者、守护者、kernel 里、门），比按“哪一边”起名更好认。
只靠 import-linter
   它看的是静态的 import 图，说不出开机实际加载了什么；推迟导入正是为预算写的，两道检查各管一个事实。
把页面工程挪进门
   要动 pnpm 工作区、justfile、拷贝的账本与打包的排除项，换不来新的边界。
