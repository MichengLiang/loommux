# 隔着网络的读者：门上的路由、页面与命令行

手里没有 loommux 这个 Python 包的读者——浏览器、curl、只有 Bash 的 Agent 与终端前的人——经门上的路由、页面与命令行拿到与 IPython 里同一页。


## 推出的形状

### Agent 那扇门与自己的页面

醒来那一页只在观察者那一侧出生：观察者在自己的进程里调用 ``cell``、``wait``，醒来拿到 ``Wakeup``，显示它的那一刻才照
交付规则把输出画成一页。守护者、HTTP 协议与检查器交出的都是状态，状态里是原文（实测：curl 读快照，一格 253,890 字整段，
没有提示语）。这是 :ref:`交付 <交付：产出原样，交到读的人眼前那一次有上界>` 里“上界只在观察者这一侧”的本意，代价也随之而来：手里没有 loommux 这个 Python 包的读者——curl、
浏览器、经 MCP 干活的 Agent——都拿不到那一页。人想调试“Agent 实际读到什么”，只能自己开一个 IPython 去等。

读的人有三种：Agent 每一轮读一页，读的就是那一页；人在浏览器里看 kernel 的此刻，也要看得到 Agent 那一页长什么样，
调试它、打磨它的措辞；curl 与脚本，两样都可能要。

约束有三条：

* 那一页的规则只有一份：``contract/delivery.py``（``o200k_base``、剥字、提示语）、``Wakeup`` 的画法与格子头的语法。在浏览器里
  用 TypeScript 再写一遍就有两份规则，迟早对不上，浏览器里看到的也就不再是 Agent 读到的。
* 那一页取决于这一次等待：为什么醒、等的是哪张票、交的时候说没说要全文、被覆盖了要去历史里取回，只有等的那一方知道。
  所以它不是 kernel 对象上的命令：命令是短事务，等待要挂起（:ref:`等待属于观察者`）；一条只读命令画得出“现在去看会
  看到什么”，画不出“为什么醒”。
* 门已经开着：守护进程与 IPython 里的 Workbench 都把 Runtime 投到一个 HTTP 地址上，那是一个 FastAPI 应用。

于是等待与画页仍是观察者的事，只是这位观察者住在门里，替隔着网络的读者等：

* ``door/app.py`` 的 ``create_app(runtime)`` 装配同一个地址：Hypermorph 的对象协议；挂在 ``/inspector`` 的检查器；根地址是
  loommux 自己的页面；三条路由 ``POST /kernels/{kernel}/cell``、``/look`` 与 ``/wait``。不另起一个服务：同一个
  进程、同一个端口多几个地址，台镜与 Hypermorph 的管家示例都这样装。
* 路由在服务端开一个本地客户端，调用 ``loommux.cell``、``look``、``wait``，把醒来那一页原样交回（``text/plain``，图处是
  占位符，:ref:`取：各扇门各取所需`）。
  参数与这三个函数一一对应，格子头照样写在 ``source`` 第一行。IPython 里 ``await`` 它、curl 敲路由、命令行（下一节）、
  MCP 的工具（:ref:`MCP 那扇门 <MCP 那扇门：管自己的 kernel，会话记得默认>`），几扇门调的是同一个函数，交回同一页。
* ``GET /kernels/{kernel}/cells/{number}/page`` 交回这一生第 ``number`` 格的那一页，不交格子、不等：人翻历史时看 Agent 读到了什么。
  它把那一格的输入摆成一次醒来的样子，交给同一个 ``Wakeup`` 画（:ref:`每一格的状态与时刻：覆盖之前留下`）。读它的是页面，所以交回按块的那一页：
  字与图照先后，加上这一格有没有换成提示语。没有读者真的醒来，不记 ``page.omitted``。
* 每个请求是一位观察者。连接断了就是走开：服务端的那次等待随之取消，格子照常跑。
* 协议的路由不变，照样交回原文。原文与那一页都是日常：原文是事实，人看的页面、检查器、Python 程序与这两条路由都从它
  取；那一页是给有预算的读者的读法。人在浏览器里看原文：他自己会滚，不用替他省。

页面照 Hypermorph 的前端基线分三层（Hypermorph 的 ``docs/explanation/frontend-baseline.rst``）：协议由守护者定；壳与
工程手艺从 ``projects/showhouse`` 拷来，账本记着来源的提交，渲染组件从 Hypermorph 的 registry 装进 ``components/live/``；
页面归 loommux。工程在 ``src/loommux/web``，构建产物在 ``src/loommux/browser``，不进 Git。``@hypermorph/view``
与 ``@hypermorph/state`` 随 hypermorph 包分发、不在 npm 上，``just web`` 建一条符号链接指向已安装的包。这几样都照旧台镜
（``projects/benchglass`` 的 ``c943e18``，它后来不用 Hypermorph 了）：它同样是 Hypermorph 仓库以外的应用。有哪几页、各画什么，见 :ref:`页面：一眼看完各台 kernel，走进去看一台`。

检查器照它自己的逻辑走：它是 Hypermorph 给“从目录里打开任意对象”的那一页，挪到 ``/inspector``，一行不改。

在 IPython 里托管时，开门要挂得上这个应用。Workbench 开门原先只挂 Hypermorph 默认的协议与检查器，这是 Hypermorph
那一侧的缺口，补在那里；托管的写法见:ref:`规格的“托管” <loommux 规格::托管>`。

``cell`` 交回“还在跑”那一页以后，接着等用 ``wait``：等主壳此刻的这一格，或点名的监视，用不着票号（下一节）。


### 命令行：每一样公共能力一条命令

读的人还有一种：只有一个 Bash 工具的 Agent，以及终端前的人与脚本。只有 Bash 的 Agent 没有 kernel 可以留住句柄：每次
调用是一个新进程，手里什么都留不住，所以每次带上地址、kernel 的号与这一格要说的话。IPython 里句柄留在命名空间，
写得短一些；能力是同一份。

所以守护者的每一样公共能力都有一条命令。命令行（``loommux/cli.py``，装好以后是 ``loommux``）是一位信使：每次
调用一个新进程，把这一次的话递到守护者的门上，把回答带回来，自己不留也不等。等待与画页住在门里那位观察者身上（上一节）：
它常驻，模块与词表都是热的，画页调的就是 IPython 里同样的那组函数，规则只有一份。命令行若也在自己的进程里连上守护者、
等、画页，每次调用都把这一整套从零装一遍（实测一次约 0.7 秒，门交回同一页十几毫秒；复现见 loommux#002）。所以
命令行的控制模型照它的寿命来：一次调用一个请求，用 Hypermorph 的一次性终端投影（Hypermorph 的
``docs/explanation/one-shot-terminal.rst``）。入口模块只导入标准库与它的运行器，包根本来就按需导入。来路三种：

* 对象的命令由 Hypermorph 的 ``hypermorph.oneshot`` 从描述投影：``daemon`` 的 ``create``、``refresh_code``、``set_recycle_when``，看板的
  ``select``，每个 kernel 的 ``submit``、``look``、``history``、``contents``、``set_description``、``interrupt``、``restart``、``recycle``，外加 SDK 给每个对象的
  ``snapshot`` 与 ``watch``。子命令名、参数名、说明与输入写法取自描述，也就是 :ref:`在声明处说话` 写下的注解与 docstring；
  它们只在源码改动时变，所以开发时把 ``Daemon``、``Board``、``Kernel``、``Presence`` 四个类的描述写成生成物 ``loommux/oneshot.json``，
  随包发出，测试核对它与源码一致。运行时读它挂到 argparse 树上，帮助不连服务；一条命令取一次描述核对契约，再打一次
  逐命令路由。``watch`` 一直开着看，走到它时才导入完整的客户端。``kernel`` 一组照 Hypermorph 木棉琴房的 ``room``：位置参数
  ``KERNEL`` 挑是哪个 kernel。根上的 ``--url`` 说是哪一台（默认取环境里的 ``LOOMMUX_URL``，没有时照最近的 ``.loommux/``
  里守护者听的地址，再没有是 ``http://127.0.0.1:8811``，与 ``serve`` 的默认相同；:ref:`谁读它`），``--caller`` 署名
  （默认取 ``LOOMMUX_KERNEL``）：在 kernel 里
  起的命令行连的是这个 kernel 的守护者，署的是这个 kernel 的号（:ref:`kernel 里的 Kernels <kernel 里的 Kernels：每一生知道自己是谁、守护者在哪>`）。
  署名是 Hypermorph 的连接约定：一个不透明的关联标签，眼下 loommux 没有一条命令读它，留着是为了要追一段工作时有处可登记、
  有处可取回（:ref:`日志：发生过什么，写给看守的人与复盘的人` 的“记下调用方”）。环境里有
  ``LOOMMUX_KERNEL`` 而没有 ``LOOMMUX_URL``，说的是“我在一个 kernel 里，它的守护者没有交出地址”：这时不退回配置里的
  地址或 8811，那里可能是另一个守护者，也可能没人听；没写 ``--url`` 就报错，说清缘故（实测退回时连上的是 8811 上另一个守护者，
  按下的命令落在别人的 kernel 上）。
* 观察者那一侧的 ``cell``、``look``、``wait`` 不是对象的命令（:ref:`等待属于观察者`），手写：打门上的三条路由（上一节），
  请求体是选项解析出的字段与要交的文字，用一次性投影的 ``post`` 发出，交回的那一页原样打到 stdout。
* 起守护进程的 ``serve`` 也手写：它是宿主，不是信使；走到它时才导入守护者、门与服务器的全部。它的值从配置目录来，
  选项只有 ``--config`` 与 ``--announce``（:ref:`配置：往上找最近的 .loommux/`）；建配置目录的 ``init`` 不连服务。

.. code-block:: text

   loommux serve [--config DIR] [--announce]
   loommux init [DIR]
   loommux [--url URL] [--caller NAME] daemon create --description 跑测试
   loommux [--url URL] kernel 7 interrupt
   loommux [--url URL] board watch --timeout 60
   loommux [--url URL] cell 7 [--source TEXT] [格子头的选项]      # 不给 --source 时读 stdin
   loommux [--url URL] look 7 --source 'progress'
   loommux [--url URL] wait 7 [--watch NAME]... [--done-within SECONDS] [--longest-quiet SECONDS]

**等就是一次工具调用不返回。**站在 Agent 那一侧：命令行这个进程挂在一个请求上，门里那位观察者替它等，守护者与 kernel
照常跑；几个 Agent 同时等，就是几个这样的请求各自挂着。等到了，那一页交回、打出来，进程退出。两个闹钟默认各 10 秒，所以命令总会回来，早于
Bash 工具自己的超时；格子没跑完，那一页写它还在跑，附最后几行，接着等就再调 ``wait``。被 ESC、Ctrl+C 或工具的超时
结束，连接随之断开，就是观察者走开：门里那次等待随之取消，格子与监视照常跑；下一次 ``wait`` 的第一帧先查此刻，已经结束的立即
交回。不想等了与停下这一格是两件事：停下用 ``kernel KERNEL interrupt``；命令行收到 Ctrl+C 只收好这次观察，以 130 退出，
不碰 kernel（:ref:`中断只打前台`，:ref:`摩擦：在格子里等`）。

**``wait`` 默认等主壳，点名就等监视，不带票号。**kernel 一次只执行一格、忙时拒收，主壳此刻在跑的只有一格，用不着票号
来指；票号是 ``cell`` 认出自己那一格的内部记账（被覆盖时凭它去历史里取回）。醒来那一页第一行写着票号与 ``In[n]``，
读的人看得出画的是哪一格。Python 的 ``wait`` 不给唤醒条件时就是这件事，命令行、路由 ``POST /kernels/{kernel}/wait`` 与
IPython 调的是同一个函数：

* 等主壳：kernel 还在启动或重启时，先等它启动好（空闲，或没能启动、死掉）：启动与重启也是主壳手上的事，``daemon
  create`` 之后接着 ``wait``，醒来就能交格子，不会撞上“正在启动”。启动好以后，第一帧上那一格已经结束、或这一生还没交过
  格子时，立即醒；否则等它结束，槽位被后来的格子占了也算结束。静默看这一格（``cell_part``）与 kernel 的状态。
* 点名监视：点名的任何一个不在运行就醒（bash 的 ``wait -n``）；名字下还没有监视、主壳上又没有在跑的格子时也醒，没有
  可等的。静默看点名的那几个。
* 要不要一次读完是那一格交的时候说的（:ref:`交付 <交付：产出原样，交到读的人眼前那一次有上界>`），``wait`` 没有这个说法，写了 ``--full-output`` 是用法错。

**输出与退出码。**投影的命令照 Hypermorph 的终端合同：stdout 一行 JSON ``{"value": …}``，诊断在 stderr，退出码
0、1、2、130、143。手写的三条交回那一页：stdout 原样是它，与 IPython 里显示的 ``Wakeup``、路由交回的 ``text/plain``
逐字相同；拿到那一页就以 0 退出，不论醒来的原因：原因是那一页的第一行，格子里的错误是那一页的内容，不是命令的失败。
拿不到那一页时非零：格子头的语法不对、``--kernel`` 指的不是 ``KERNEL``，2（用法错，与终端合同同一个数；选项在本地就解析，源码里的
格子头由门判，回 422）；没有这个 kernel、守卫拒收，1，门交回的那句原因写在 stderr；连不上、回答没到，1，Ctrl+C，130，
诊断照一次性投影的合同由 ``post`` 写。

**说明与选项只维护一份。**

* 帮助取自函数本身：手写的命令以同名函数的 docstring（``inspect.getdoc``）整段作帮助，字段在内，后面接终端的追加段，首行作
  短帮助；``loommux --help`` 是包的 docstring 整段加终端的追加段。字段不切：交进去的格子在 IPython 里，正文的 Python 写法
  在格子里照样用（:ref:`说明：一份正文，各扇门各自读`）。docstring 与对象描述一样
  只在源码改动时变，开发时与投影的生成物一起写成 ``loommux/help.json``，测试核对它与源码一致；看帮助时不导入
  ``loommux.observer.waiting``，也不连服务。投影的命令取自对象描述。
* ``cell``、``look``、``wait`` 的选项就是格子头的语法：命令不声明它们，把剩下的参数原样交给 ``contract/header.py`` 的解析器，写错、
  缩写都照格子头的规矩拒。选项的说明写在那个解析器上，命令的帮助读那一处。命令行上写选项与在源码第一行写格子头是同一
  套语法；两处都说了同一件事，以命令行上的为准（:ref:`格子头 <格子头：提交与等待写在一起>`）。同一个解析器按读者收选项：``look`` 不认 ``--watch``，
  ``wait`` 不认 ``--full-output``。解析器只导入标准库：IPython 的输入清理只有 kernel 那一侧化掉格子头时用，在那里才导入。
  命令不声明选项，argparse 就写不出它们，所以 usage 行由命令行照同一张选项表写：``KERNEL`` 在前，与 ``main`` 拒收写在号前面的
  选项一致（argparse 自己写的 usage 把位置参数排在选项后面）。
  是哪个 kernel 由位置参数 ``KERNEL`` 说，命令行每次把话说全；源码的格子头写了 ``--kernel``，门核对是不是同一台（:ref:`格子头 <格子头：提交与等待写在一起>`）。
* 命令行自己只多一个 ``--source``：要交的文字，与投影出来的 ``submit``、``look`` 同名。不给时读 stdin：Bash 里用 heredoc
  写多行，不和引号较劲。

``serve`` 是原来 ``python -m loommux`` 的那个入口；``python -m loommux`` 现在与 ``loommux`` 是同一组
命令，起守护进程写 ``loommux serve``。


## 边界

* 页面要先构建（``just web``）；没构建时根地址不挂，协议、检查器与门上的路由照常。


## 考虑过、因何不取

**浏览器里自己画 Agent 那一页。**要用 TypeScript 再写一份剥字、数 token 与提示语：两份规则迟早对不上，浏览器里看到的
就不是 Agent 读到的。那一页由 Python 画，路由交回它。

**kernel 对象上一条“画那一页”的只读命令。**那一页取决于这一次等待为什么醒、等的哪张票；命令不等，画不出来。

**给 Agent 另起一个网络服务。**同一件事两个进程、两个地址；门本来就开着，多挂两条路由就够。

**检查器里加一块“Agent 视角”。**检查器是 Hypermorph 给任意对象的一页，不认得 loommux 的交付规则；应用自己的页面
归应用（前端基线的“应用层”）。

**命令行是又一位客户端：在自己的进程里连上守护者、等、画页。**这一条曾经以“命令行手里就有同一组函数，绕一道路由只是
多一层网络形状的转述”否掉打路由。手里的这组函数并不便宜：每次调用都要导入 Hypermorph 的客户端、jupyter_client、
IPython，加载 ``o200k_base`` 词表，建一个 HTTPX 客户端，一次约 0.7 秒；门里那位常驻的观察者交回同一页十几毫秒
（loommux#002）。规则只有一份这件事，靠的是画页只在一个函数里，不靠每位读者在自己身上重做一遍；门调的就是它。

**手写的命令用 Hypermorph 的 ``run_application``，或照投影的合同交 ``{"value": 那一页}``。**那一页是给读的，JSON 把
换行写成 ``\n``；``run_application`` 交出值以后等停止请求，适合“进入一个应用、等它说走”，不是一次等待。路由交回的也是
纯文字。

**在命令行的树上为 ``cell``、``look``、``wait`` 另外声明 ``--done-within``、``--longest-quiet`` 这些选项。**一个语法两份，迟早对不上，格子头的
规矩（不缩写、不收位置参数）也得再写一遍。

**看帮助时导入 ``loommux.observer.waiting`` 取 docstring，或用 AST 现读源码。**导入它要装起整套观察者，看一次帮助付一次全价；
AST 现读要随包带源码、每次解析。docstring 只在源码改动时变，开发时写进生成物，测试守着它与源码一致。

**命令行的 ``wait`` 带票号。**主壳此刻只有一格，票号是 ``cell`` 内部的记账；无状态的调用方每次带上 kernel 的号就够。

**``python -m loommux`` 只起守护进程，命令行另起一个名字。**一个程序一组命令，读一遍 ``--help`` 全看得到；起守护进程
改写 ``loommux serve``，旧写法一次改掉，不留兼容。

**命令行的 ``KERNEL`` 可省，号取自格子头的 ``--kernel``。**可省的位置参数在 ``parse_known_args`` 下会把选项的值吞成位置参数
（实测：``cell --done-within 5`` 得到 ``5``，``cell --kernel a/b --done-within 5`` 得到 ``a/b``）；号写成数以后更糟，吞进来的 ``5`` 本身就是
一个合法的号，格子会悄悄交给 5 号。从源码里读格子头还要 IPython 的输入清理，命令行的入口只导入标准库。命令行每次把话说全，
``KERNEL`` 照旧必写，源码里的 ``--kernel`` 由门核对。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 32 30 38

   * - 这里的
     - 来自
     - 取了什么
   * - 门里替读的人等、交回那一页
     - Hypermorph 的 MCP 投影里的 ``wait`` 工具；loommux 0.4 的 ``run_cell``
     - 小助手住在门的一侧，一次请求就是一次等待
   * - 同一个地址挂协议、检查器与页面；仓库以外的页面工程
     - 旧台镜（``projects/benchglass`` 的 ``c943e18``）与 Hypermorph 的管家示例
     - ``door/app.py`` 的装配；符号链接指向已安装包的 JavaScript；壳与组件按拷贝对齐
   * - 对象的命令投影成命令行，位置参数挑实例
     - Hypermorph 的一次性终端投影 ``hypermorph.oneshot``（``docs/reference/one-shot-terminal.rst``）与木棉琴房的 ``room`` 一组
     - 命令行的寿命决定它的控制模型：静态的在开发时生成、运行时一次请求；帮助不连服务，挑实例由应用的树交出；
       终端合同（stdout 一行 JSON、退出码）
