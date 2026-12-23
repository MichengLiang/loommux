# 039 watches、Outputs、Kernels 也搬进 in_kernel/prelude：生来就有的能力现在住在两处

:发现: 2026-12-14，小汤，做完 heredoc、给 in_kernel 分出 prelude 时；小亮让记成愿望
:代码版本: ``6750dc3``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 愿望
:影响: 在 in_kernel 里加能力、找能力的维护者：同一类东西有两种放法；使用者碰不到
:相关: loommux#028 同在 watches.py
:复测: ``f9ecf5a`` 上还是两处。引用照数：``docs/`` 与 ``maintenance/`` 里 11 份文章、``keeper/process.py`` 3 行、``contract/names.py`` 1 处、测试 4 份（``tests/in_kernel/`` 的 test_watches、test_kernels、test_history，``tests/contract/test_logs.py``）；loommux#028 已经关了，不用再顾先后。从立了 ``prelude/`` 到现在，没有新的能力住进去

## 现象

``6750dc3`` 给“使用者写格子时直接碰的、开机就在的能力”立了一个家 ``in_kernel/prelude/``，准入三条写在
``docs/explanation/prelude.rst`` 的“一个地方，三条准入”。住进去的只有 heredoc；更早的三样照那三条也该在里面，眼下仍与水电平铺在
``in_kernel``：

* ``watches``：``src/loommux/in_kernel/watches.py``，开机时 ``shell.push({"watches": …})``。
* ``Kernels``：``src/loommux/in_kernel/kernels.py``。
* ``Out``（类 ``Outputs``）：在 ``src/loommux/in_kernel/history.py`` 里，与记录器同一个文件、同一个扩展。

想知道 kernel 里生来有什么的人，看 ``prelude/`` 只看到一样；要加一样的人，照着邻居学，会学到两种放法。

不搬的也想过。``in_kernel/header.py`` 留在原处：格子头的语言在 ``contract/header.py``，等待的说法归观察者，kernel 里这一半只是把它化掉，
使用者看不见。``in_kernel/sideband.py`` 留在原处：``notify``、``speaker`` 要导入，是给写环境工具的人的。

## 要动的

``watches`` 与 ``Kernels`` 是挪文件、改引用。``Outputs`` 要先拆。``history.py`` 的模块说明写着它为什么与记录器住在一处：读的是
记录器手上的东西，正在跑的与迟到还没拼上的只在记录线程手里，读也经记录线程的收件箱（``Outputs._ask`` 往收件箱放一个 ``_Read``，等它
填好）。这个理由说的是“读经记录线程”，不是“``Outputs`` 这个类在同一个文件里”。

推出的形状（读代码推的，没有做过）：收件箱、``_Read`` 与“问一句、等回音”留在记录器，由它交出一个只会问的入口；``Outputs`` 是站在
这个入口上的显示与切片，搬进 ``prelude/``，自成一个扩展，``--ext`` 排在 ``in_kernel.history`` 后面。方向是 ``prelude`` 认识水电，水电不认识
``prelude``，合同里“每一层里没有环”守着它。

引用在哪里（``6750dc3`` 上 ``rg 'in_kernel[./](watches|kernels|history)'``，不算生成物、问题记录与页面工程）：``docs/reference/spec.rst`` 7 行、
``keeper/process.py`` 4 行、``docs/explanation/life.rst``、三份 ``reading*.rst``、``docs/reference/api.rst``、几篇设计、
``tests/test_watches.py``、``test_kernels.py``、``test_history_outputs.py``、``test_logs.py``、``maintenance/workbench.ipy``。后者说的是
``history.py`` 的 ``_write_inputs``，那一半不搬。

loommux#028 也在 ``watches.py``。先修它再搬，或同一次做：它写着的行号以它自己的代码版本为准。

## 修复要守住的

* 使用者看不出搬过：三个名字、行为、``%who`` 列不列（``watches`` 列，另两个不列）、``?`` 读到的说明都不变。
* ``Outputs`` 照旧读得到正在跑的那一格与迟到的输出，读之前发出的消息都已处理完；主壳与子壳都能读。
* 记录器不依赖 ``Outputs``：``Outputs`` 那个扩展没加载成，每一格的输出照样写进历史，守护者翻得到。
* 开机仍不导入 Hypermorph（``tests/test_organization.py`` 的 kernel-boot 一条），``--ext`` 的清单与模块相等。
* 旧路径不留转发的模块。
* 合进主线，要等每天用的守护者起自 ``c1b296f`` 或更新的代码（守护者日志里 ``daemon.listening`` 的时刻晚于它，``daemon`` 上有 ``code``）。更早的那一台手上拿着旧的 ``--ext`` 清单，
  新开的 kernel 却从源码树现导入，模块一搬走，那台 kernel 就没有 ``watches``、``Out`` 与 ``Kernels``。之后的守护者留着自己启动时的那一份，清单也在那一份里
  （``docs/explanation/code.rst``，loommux#061），随时可以合；想让它不重启就用上，``loommux daemon refresh-code``。

## 解决

:提交: ``47f87be``

``watches``、``Out``、``Kernels`` 与 heredoc 一起住进 ``in_kernel/prelude/``，一样一个扩展，清单里排在水电后面，旧地址不留转发。``Out`` 先从记录器里拆出来（``7cd7fd1``）：
收件箱与“问一句、等回音”留在 ``history.py``，交出只读的 ``history.reader()``，显示与切片住在 ``prelude/outputs.py``。

写下以后多出来的一处：loommux#063 让 ``lifeline`` 导入了 ``watches``，照“要动的”只挪文件，水电就反过来认识能力了。现在 ``lifeline`` 开一个登记口
``before_leaving``，``watches`` 自己来登记收场；方向由 import-linter 的一条合同守着，“每一层里没有环”只在恰好成环时才响，守不住它。

“修复要守住的”里有一句说错了：``%who`` 从来不列 ``watches``，新旧实测都是，扩展加载时放进去的名字 IPython 都当作开机就有的。

设计在 ``docs/explanation/prelude.rst`` 的“住着哪几样”与“能力认识水电，水电不认识能力”。
