# 065 一台 kernel 的看护头尾在舱壁外：盘满时申请一台，或回收一台时出错，守护者跟着倒，所有人的 kernel 都没了

:发现: 2026-12-23，小汤，审 0.13.1 以后的提交时
:代码版本: ``f1c9064``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 缺陷
:影响: 同一个守护者上的每一个人：别人的一台出错，自己的变量与正在跑的活儿一起没了
:涉及: ``src/loommux/keeper/supervision.py:213``、``src/loommux/keeper/supervision.py:217-221``、``src/loommux/keeper/supervision.py:226-230``

## 现象与复现

``docs/explanation/keeper.rst`` 的“一台出错，只淹这一台”说错在哪一台就停在哪一台，舱壁却只围住了读者与“按每一份计划跟进”那一处。看护 ``_tend`` 的头尾在外面，抛出的异常
一路冒进守护者的任务组，守护者退出。2026-12-23 在真的守护者与 kernel 上各试一次，两次都是整台守护者没了：

* 头：``tempfile.mkdtemp`` 给这一台建目录。换成抛 ``OSError(ENOSPC)`` 再申请一台，守护者以 ``ExceptionGroup`` 退出，已经开着的那台一起没。真的盘满时就是这样。
* 尾：``retire()`` 收掉这一生。让 ``_reap`` 或 ``shutdown_kernel`` 抛一次 ``RuntimeError``，再回收这一台，同上。scope 这一步很难出错；进程树靠 psutil 扫全机，它抛过
  ``RuntimeError``（loommux#031）。

两处都在 0.13.1 以前就有。``docs/explanation/platforms.rst`` 讲 Windows 留口的那一段早就写着“在监督的舱壁之外，抛出会带倒整个监督”，当时只当成给译本的提醒。

## 修复要守住的

* 兄弟 kernel 照常，守护者不退出，日志里有 ``crash`` 与回溯。
* 建不出目录的那一台变成“没能启动”，原因读得到，之后重启得起来。
* 回收出错的那一台照样离开目录：守护者退出时等的是目录空（``let_everyone_leave``），它不离开，就一直等。
* 收不掉时不收 kernel 的尸：进程号让给了别人，进程树那种边界就会收错进程。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/065-one-kernel-takes-the-keeper-down.rst``）

目录改在拉起时建（``KernelProcess._spawn``），名字就是号；建不出来走“没能启动”那条现成的路。回收（``_Tending.retire``）与看护结束前的最后一遍（``_Tending.sweep``）各自接住没想到
的错，写 ``crash``：回收出错，对象照样离开目录，再收一遍；还收不掉，只杀 kernel 那一个进程、不收尸。

``tests/keeper/test_isolation.py`` 添了三条，改之前都红：收的那一步错一次、每次都错、建不出目录。设计补在 ``docs/explanation/keeper.rst`` 的“一台出错，只淹这一台”。
