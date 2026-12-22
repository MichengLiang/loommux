# 发出去的 wheel：运行时副本随它带走

loommux 建在 Hypermorph 上，Hypermorph 用书帖（quire）的方言读者切说明，方言读者建在圈点上：这三样都没有发布。loommux 的说明处处点名的
shellwork（管外部命令的作业，:ref:`loommux 的设计：为什么是这个形状` 的“围着它的一圈工具”）也没有发布。工作台里它们是 uv 工作区的成员，离开工作台，照 loommux 的
声明装出来的不是它们。这一篇说发出去的 wheel 怎样带着它们：副本是什么、住在哪里、从哪里来、怎样核对，以及它们怎样只进发出去的 wheel，
工作台里照旧用活的上游。


## 服务于谁

* 在工作台之外装 loommux 的：PyPI 上的使用者，CI 上的 macOS 与 Linux 机器。一次安装就装得上、起得来。
* 在工作台里一起改 loommux 与 Hypermorph 的人：用的是活的上游，改了就生效，副本不挡在中间。
* 读公开仓库的人：看得出每一份副本从哪个仓库的哪个提交来、是不是原样。


## 约束

下面每一条都出自实测、读码或小亮定下的意志。实测的复现在 loommux#030。

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - 事实
     - 对设计的约束
   * - 小亮定下的（2026-12-10）：不等 Hypermorph 开源，打一份副本随 loommux 带走；只带运行时要的，开发工具不打包；副本进公开仓库可以，
       以后 PyPI 上的 wheel 也带着。发 0.5.0 时定下许可证：整个仓库与 wheel 用 Apache-2.0（与 0.1–0.4 相同），副本（Hypermorph、方言的读者、
       圈点）随 loommux 以 Apache-2.0 分发；上游自己的仓库没有写许可证
     - 副本是 loommux 仓库的一部分，只含运行时的闭包，与 loommux 同一个许可证（``LICENSE``、pyproject 的 ``license``）
   * - 运行时的闭包按实际导入算（读码）：loommux 只导入 ``hypermorph``；Hypermorph 切说明时才导入书帖的 ``quire.rest.notation``，它只导入
       圈点（书帖《方言的读者自成一个模块》）；圈点不依赖别的包。quire 其余部分、docparts 与它们带来的依赖都是开发工具。Hypermorph 包里的
       ``examples`` 是它的演示与教程，示例以外的代码不导入它们（读码：提到它的只有一处注释与一处 docstring）
     - 副本是三样，各按运行时取子集：hypermorph（不含示例）、quire 的读者（``quire/__init__.py``、``quire/rest/__init__.py`` 与 ``quire/rest/notation.py``）、圈点
   * - Hypermorph 运行时从包目录送出构建好的页面（检查器、``/protocol`` 的状态脚本）；源码与 Node 依赖只在构建时用。它的交付件从提交导出、
       页面已经构建好，同一个提交打出逐字节相同的 wheel（实测：从同一个提交重打，哈希相同）
     - hypermorph 的副本取自交付件的 wheel，不取源码：wheel 里该装什么，由 Hypermorph 自己的打包配置定一次
   * - Hypermorph 运行时不读自己的分发元数据（读码：没有 ``importlib.metadata``）；PyPI 上有一个无关的同名包 ``hypermorph``
     - 副本不带 dist-info，发出去的 wheel 的元数据里不写 hypermorph、quire、圈点与 shellwork
   * - 小亮定下的（2026-12-15）：shellwork 随 loommux 一起发，许可证同其余副本，随 loommux 以 Apache-2.0 分发。loommux 自己不导入它
       （读码）；它的说明照 shellwork 本来的写法举例（:ref:`说明：一份正文，各扇门各自读`），在工作台之外装 loommux 的人却没有这个包。shellwork 只依赖标准库，
       ``tools`` 这组 extras（jq、pytest-reportlog）只在查报告、读 pytest 的报告时用（shellwork 的 D-031）
     - 副本有第四样：shellwork 整个包，不在导入的闭包里，由这条意志带上；不带它的 extras，元数据不因它多一条依赖
   * - 在 IPython 里托管守护者时，宿主手里的对象来自 ``hypermorph`` 这个包（推断）
     - 副本保持原来的导入名，不改写成 loommux 名下的私有名字：改了，副本里的类与宿主的类对不上，``except`` 接不住宿主抛的异常
   * - uv 0.13（实测）：工作区成员不能再写路径来源；uv_build 的 ``data`` 与 hatchling 的 ``force-include`` 都把副本放进可编辑安装，盖住活的
       Hypermorph；hatchling 的构建钩子只在真正的 wheel 里加，可编辑安装不沾，从 sdist 重建的 wheel 也带着；依赖组里的工作区成员照样
       可编辑地装进共享环境，不进 wheel 的元数据
     - 工作台里只用活的上游，副本只进发出去的 wheel：构建后端换成 hatchling，副本由构建钩子放进去；工作台里的 hypermorph 写在依赖组里
   * - 仓库公开，CI 在 GitHub 上从仓库建 wheel；workbench 根仓库是私有的
     - 副本提交进 loommux 仓库，源码包带着它们；构建时不回工作台去取
   * - 副本里不改，缺陷回上游修，与 ``web/vendored.json`` 的前端副本同一个合同（:ref:`页面工程`）
     - 账本记来源与每个文件的哈希，离线核对进门禁
   * - 门禁的文档车道在 quire 的图上查项目根以下每个 ``.py`` 写下的引用；副本里 Hypermorph 的 docstring 指着 Hypermorph 自己的文档。
       ``.gitattributes`` 的 ``text=auto`` 在提交时改写换行
     - 图不读副本（``.quire/config.toml`` 的 ``exclude``）；副本原样入库（``vendor/** -text``）；ruff 不查副本
   * - hatchling 1.33（读码、实测）：选文件时顺着符号链接往下走，每个目录只进一次；项目根 ``node_modules/.pnpm`` 里有 pnpm 指回
       ``src/loommux/web`` 的链接，按名字排在 ``src`` 前面。从项目根往下走，页面工程经那条链接先被走到、在那一路被 ``.gitignore``
       丢掉，真的 ``src/loommux/web`` 随之被跳过（源码包与从它重建的 wheel 都少了页面工程的源码）
     - 源码包写 ``only-include``，只从列出的几处往下走
   * - testguards 的层级（读码）：建、装分发物的测试是端到端
     - 冒烟标 ``e2e``，改代码中的单元层不等它（:ref:`loommux 的测试：分几层、怎样判、什么时候跑什么` 的“三层”）


## 推出的形状

### 副本住在 vendor/，从提交取

``vendor/hypermorph``、``vendor/quire``、``vendor/quandian`` 与 ``vendor/shellwork`` 在项目根，不在 ``src`` 下：可编辑安装、类型检查
与测试的导入都看不见它们。

.. list-table::
   :header-rows: 1
   :widths: 16 24 60

   * - 副本
     - 来源的仓库
     - 取什么
   * - hypermorph
     - Hypermorph 的仓库
     - 交付脚本 ``scripts/delivery/deliver.py`` 打出这个提交的 wheel，取其中的 ``hypermorph/``，不取 ``hypermorph/examples/``：示例是演示与
       教程，运行时不导入。检查器的页面是运行时送出的，照带；``javascript/`` 也带，loommux 的页面工程经 ``web/hypermorph`` 链接读其中的
       ``@hypermorph/view`` 与 ``@hypermorph/state``（:ref:`页面工程`），CI 上建页面要用它。其余构建时才用的小件（``package.json``、锁文件、
       检查器页面的源码等，合计不到 1.5 MB）不另开例外
   * - quire
     - quire 的仓库
     - 方言的读者：``src/quire/__init__.py``、``src/quire/rest/__init__.py`` 与 ``src/quire/rest/notation.py``。这两个 ``__init__`` 只有说明，
       不导入别的，读者只导入圈点
   * - quandian
     - workbench 根仓库
     - ``playground/quandian/src/quandian/`` 整个包：src 布局、只有 ``.py``，与它的 wheel 是同一份
   * - shellwork
     - workbench 根仓库
     - ``projects/shellwork/src/shellwork/`` 整个包，取法同圈点

四样都从一个提交取，不读工作区：账本上的提交号就是这些字节的来历。同步前，来源仓库里要取的那几处有没提交的改动，先列出来。

### 账本：来源、哈希与副本要的依赖

``vendor/vendored.json`` 照 ``web/vendored.json`` 的样子记：``sources`` 下每个来源一项，写它的仓库（相对账本）、提交、取哪些（``take``）与
明写不取的（``leave``，写来源里的路径），hypermorph 另记交付件的文件名与哈希、副本要的第三方依赖（``requires``）；``copies`` 下每个文件
一项，写来自哪里与 sha256。不取什么、为什么，理由写在这一篇（上一节的表），账本只记取舍。

``requires`` 从交付件的元数据取：loommux 依赖 hypermorph 的那一条用了哪几组 extras，就取这几组与基础的依赖，去掉同样随 wheel 带走的
quire，照原文记。带着 extras 以外条件（平台、Python 版本）的依赖，同步停下请人来定：那种条件要原样留给装 wheel 的机器判断。

``scripts/vendor.py`` 管账本，三个命令：

* ``sync``：每个来源各跟到自己仓库的 HEAD（``--commit 来源=提交`` 跟到指定的），重写 ``vendor/`` 与账本。同步单独成一个提交，说明写上游各到了
  哪个提交。
* ``check``：离线核对，见下一节。
* ``verify``：从账本记下的提交重新推出副本，与账本逐一比。它要上游的仓库，同步与审读时在工作台里用。

### 核对：离线的那一半进门禁

``tests/repository/test_vendor.py`` 在门禁里跑 ``check``；它不碰上游，CI 上（``.github/workflows/ci.yml``）也跑，公开仓库上来的拉取请求改了副本，
在那里报出来：

* 账本里的每个副本都在，逐字节相同；``vendor/`` 下没有账本以外的文件。前端的账本只查列出的文件，因为那里的目录里混着本地写的文件；
  ``vendor/`` 里只有副本。
* 副本之间的导入落在副本里：导入的是哪个来源的模块，那个模块就在副本里；``from x import y`` 的 y 不是子模块，就该是 x 顶层绑定的名字。
  只带了一部分的 quire 最容易漏：上游多导入一个模块，工作台里照样能用，离开工作台才 ``ModuleNotFoundError``。第三方的导入不查，
  可选的 extras 本来就只在装了它们时才导入。存根（``.pyi``）登记的、账本明写不取的子模块不算缺：Hypermorph 的存根以 lazy-loader 登记
  ``examples``，有人访问 ``hypermorph.examples`` 时才导入；``.py`` 里导入不取的那几处照报，那是运行时真会走到的。

另一条测试核对 git 不忽略副本里的任何一个文件：``.gitignore`` 里不带前导斜杠的 ``dist/``、``tmp/`` 也盖住副本里同名的目录，工作台里
文件在、账本相符，提交里却没有它们。

从提交重新推出、与账本比（``verify``）不进门禁：CI 与公开仓库里没有上游的仓库。副本落后于上游也不是错，门禁不查：真不兼容由下一节的
冒烟报出来。

### 只进发出去的 wheel

构建后端是 hatchling（``pyproject.toml`` 的 ``[build-system]`` 上面写着为什么不是工作区成员常用的 uv_build）。``hatch_build.py`` 的钩子在
构建真正的 wheel（hatchling 交来的 ``version`` 是 ``standard``）时，把 ``vendor/`` 下的每个目录放成 wheel 里顶层的同名包；账本是文件，
不进 wheel。可编辑安装交来的是 ``editable``，钩子什么都不做：共享环境里的 loommux 是指向 ``src`` 的一个 ``.pth``，``hypermorph``、
``quire``、``quandian`` 与 ``shellwork`` 仍从工作区成员来。源码包以 ``only-include`` 列出 ``src``、``tests``、``docs``、``scripts``、
``vendor``、``hatch_build.py`` 与 ``README.md``，从它重建的 wheel 照样带着副本；构建好的页面被 ``.gitignore`` 忽略，写成 ``artifacts``。
换后端前后，wheel 与源码包里 loommux 自己的文件逐个相同（2026-12-10 对照，只少了 uv_build 写的 ``pyproject.toml.orig`` 与它误收的一份
``.pytest_cache``）。

``dependencies`` 只写第三方：账本里 ``requires`` 的每一条原样在里面，loommux 自己要得更紧的写在同一条里。工作台里的 hypermorph 与 shellwork
写在依赖组 ``workbench`` 里，来源仍是工作区成员；根的 ``default-groups = "all"`` 让 ``uv sync --all-packages`` 照样把它们可编辑地装进共享
环境，它们不进 wheel 的元数据。

守着这一节的，前两条在 ``tests/repository/test_dependencies.py``，冒烟在 ``tests/journeys/test_wheel.py``：

* 元数据里不写副本的名字；副本要的每一条都声明了，extras 不少，约束原样在声明里（声明可以更紧，不能更宽）。
* 工作台里的 ``hypermorph``、``quire``、``quandian`` 与 ``shellwork`` 都不从 site-packages 来：钩子漏进可编辑安装时，这里报出来。
* 冒烟（端到端，约 7 s）：离线建 wheel，``uv venv`` 一个全新的环境，离线装进 wheel 与锁里的第三方依赖（约束由
  ``scripts/warm_cache.py`` 从 ``uv.lock`` 导出，不含工作区成员），不把工作区成员的源码交给解析器；再用那个环境跑验收的脚本 ``scripts/accept.py``
  （贡献指南的 :ref:`验收：装好的那一份真的用得了`）：切一段说明，走到副本里的 ``quire.rest.notation`` 与圈点；起守护进程，kernel 照 README 的开机文件装上
  shellwork，交一格，回收。CI 与发布以后的验收走的是同一份脚本，只是装进来的不同：那里是 CI 建的、PyPI 上的，依赖照当天能取到的最新版解析。
  uv 缓存缺了构建后端或锁定的版本时，它说出补法：``just warm-cache``（要联网，不进门禁）。关掉钩子重跑，它在 ``import hypermorph`` 上失败。


## 边界

* 同一个环境里另装 PyPI 上无关的 ``hypermorph`` 或 ``quire``，与副本写同样的顶层包，互相覆盖。``quire`` 0.2.0 是一个归档网络小说的工具，
  它的 wheel 里就是顶层的 ``quire``，装在后面会盖掉副本的 ``quire/__init__.py``（2026-12-21 查过）。PyPI 上眼下没有叫
  ``shellwork``、``quandian`` 的包（同一天查过）。
* wheel 带着 shellwork，kernel 开机却不导入它：开机装什么由那棵树的 ``.loommux/startup/`` 定（:ref:`生来就有的能力：prelude` 的准入）。说明里写的
  “开机就在”，要那里有一个开机文件写 ``import shellwork`` 与 ``%load_ext shellwork.ipython``，与 workbench 的 ``20-shellwork.ipy`` 一样。
  说明指着的教程 ``projects/shellwork/IPYTHON.md`` 是工作区里的路径，wheel 里不带，shellwork 的 docstring 照样在。
* 工作台里的 loommux 用的是活的上游，副本可能落后于它；两边不兼容时，由冒烟报出来，同步一次。
* ``hypermorph.examples`` 在发出去的 wheel 里不在：存根照旧登记着它，访问它是 ``ModuleNotFoundError``。
* 副本解开 16.0 MB、798 个文件（2026-12-10，Hypermorph ``124f397e``），其中检查器的页面 13.6 MB、551 个文件。页面的构建产物文件名
  带哈希，每次同步整批换掉。


## 考虑过、因何不取

**提交交付件的 wheel 文件本身，构建时再解开。**一个不透明的二进制，公开仓库里读不到副本，同步时的差异也看不见；quire 与圈点没有
交付件，仍要拆成源码，副本就有了两种形态、两套核对。

**构建时回工作台去取。**公开仓库与源码包都不自足，CI 建不了。

**改写导入名（pip 的 ``_vendor``、pypa/vendoring 的做法）。**宿主手里的对象来自 ``hypermorph``，副本里同名的类与它对不上。

**在工作区里用路径来源依赖交付件（Hypermorph 推荐给别的项目的做法）。**uv 不许工作区成员再写路径来源；路径依赖也会装进可编辑安装，
盖住活的 Hypermorph。

**不换构建后端，打完 wheel 再往里塞文件。**pip 与 CI 从源码包现场构建时走的是构建后端的钩子，不跑这段后处理。

**源码包从项目根往下走（hatch 的 ``include``），或开 ``skip-excluded-dirs`` 不进被忽略的目录。**前者经 ``node_modules`` 里 pnpm 的链接先走到
页面工程，真的那一份被跳过（约束表的实测），``include`` 的规则还按 gitignore 的写法在任何深度匹配（``README.md`` 收进了缓存目录里的同名
文件）；后者连构建好的页面（被忽略、写成 ``artifacts``）也不进。

**hypermorph 整包照搬，示例也带。**小亮定的是只带运行时要的，开发工具不打包；示例是 Hypermorph 的演示与教程，运行时不导入，quire
只取读者的三个文件就是同一条规矩：副本按运行时取子集。示例占整包的四分之三（三个示例各带一份 13.6 MB 的构建好的页面，文件名带哈希，每次
同步整批换掉，公开仓库的历史跟着长）。存根仍登记着 ``examples``，那是 lazy-loader 的惰性登记，不访问就不导入。

**门禁里从提交重新推出、与账本比。**要上游的仓库，CI 与公开仓库里没有。

**第三方依赖的核对放在同步里。**``dependencies`` 会在不同步的时候被改；放在门禁里，每一次提交都核对。

**dependencies 写成动态的，由构建钩子换掉 hypermorph。**工作区里 uv 要先构建才读得到元数据；声明也不在一处看得见。


## 借了谁的认识

.. list-table::
   :header-rows: 1
   :widths: 30 34 36

   * - 这里的
     - 来自
     - 取了什么
   * - 账本、哈希与离线核对
     - ``web/vendored.json`` 与 ``projects/showhouse`` 的 vendoring 合同（:ref:`页面工程`）
     - 来源钉到提交，每个文件记哈希，副本里不改，修好上游再同步
   * - 副本随包走
     - pip 的 ``_vendor`` 与 pypa/vendoring
     - 运行时的依赖随分发一起走；不取改写导入名
   * - 从提交导出、可复现，全新环境里装
     - Hypermorph 的交付件与分发验收（它的 ``maintenance/build-and-check.rst`` 的“交付到别处”）
     - wheel 里装什么由上游定；证据是装进全新环境以后跑得起来
