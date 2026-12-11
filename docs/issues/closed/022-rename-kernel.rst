# 022 守护者给 kernel 改名

:发现: 2026-12-07，小汤，盘点 loommux 叠回时小亮定下排期
:代码版本: ``6644416``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 愿望
:影响: 想给一台 kernel 换个名字时只能收掉重开，命名空间与正在跑的监视随之丢掉

## 要做的

守护者本来就管着 kernel：拉起、重启、中断、回收。再加一个改名，是普通的一项管理功能。老 loommux 有 ``loommux.rename``，
这里还没有。不急，排在 loommux#019（叠回 loommux 的仓库与改名）之后。

老 loommux 里改名多半是为了保命：没有名字的私有主 kernel 离开后不保留，体征因此提示 ``loommux.rename(loommux.self, "任务名")``。
这里每个 kernel 在 ``create`` 时就有名字，回收看策略与在场（:doc:`/explanation/recycling`），那条理由不在了；改名只是改名。

## 名字此刻钉在哪里（2026-12-07 读代码得出，没有另测）

* 拉起每一生时写进那一生的环境：``src/loommux/keeper/process.py:163`` 的 ``NAME_VARIABLE``。kernel 里的 ``Kernels.name``
  （``src/loommux/in_kernel/kernels.py``）、kernel 进程日志的标签（``src/loommux/in_kernel/logs.py:100``）、命令行 ``--caller``
  的默认（``src/loommux/cli.py``）都读它，这一生派生的进程也继承它。改名时正在跑的这一生，手里还是旧名字。
* 身份是路径：子 kernel 是 ``<父的名字>/build``，组就是名字（:ref:`一组 kernel：号就是组，回收带走子树`）。给有孩子的 kernel
  改名，整棵子树的身份都变。
* 别人按名字握着它：MCP 会话的默认、格子头的 ``--kernel``、``Kernels.get`` 交回的句柄、页面，与日志里按 kernel 记下的记录。

## 修复要守住的

* 改名以后，这一生说自己是谁（``Kernels.name``、kernel 进程日志的标签）说的是新名字；已经派生出去的进程继承的环境改不了，
  说明里写明这一点。
* 子树跟着改，组不散。
* 新名字的规矩同 ``create``：撞上已有的以 ``NameTakenError`` 拒收，带 ``/`` 的以 ``SlashInNameError`` 拒收。
* 握着旧名字的一方得到看得懂的结果，不会悄悄落到另一台 kernel 上。

## 解决

:提交: ``b0b0389``

这份记录要的“改名”由号与描述的设计取代：身份换成守护者发的号（一生不变、不复用），原来的名字退成 kernel 对象上可改的描述。记录里列的难处随之不在：环境里只有号，改描述不碰它；号的路径不随描述变，子树与组不动；描述可以重复、可以带 /，撞名与斜杠两种拒收删掉；握着号的一方照旧找得到同一台。设计在 docs/explanation/keeper.rst 的“号与描述：地址不变，含义可改”（f092a90），代码在 5d5b42e（发号、身份改成号）与 b0b0389（set_description、MCP use 接上时改描述、Kernels.set_description），测试见 tests/test_groups.py、tests/test_kernel.py 的 set_description 一条、tests/test_mcp.py 与 tests/test_kernels.py。
