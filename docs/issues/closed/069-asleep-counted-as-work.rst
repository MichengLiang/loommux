# 069 电脑睡着的时间算进耗时，日志又不写几点开始：复盘的人要自己认出哪些是假的

:发现: 2026-12-24，小汤，翻三周日志找最慢的格子时
:代码版本: ``fb01aa7``
:性质: 缺陷
:影响: 复盘日志的人：最慢的几格全是假的，要自己绕一圈才认得出；读醒来那一页的 Agent：照页上的耗时估下一次会估到几十倍
:涉及: ``src/loommux/keeper/kernel.py:83-86``、``src/loommux/observer/page.py:428-435``、``src/loommux/observer/waiting.py:559-589``
:相关: loommux#012 自动回收为什么照旧算墙上的时间

## 现象与复现

耗时是 ``finished`` 减 ``started``，两个时刻都是 kernel 打在消息头里的墙上时间；电脑睡着时墙上的钟照走，醒来那一格就多出睡着的那一段。等待的闹钟走单调钟，
睡着时停住，所以同一行上两个数对不上（2026-12-23，合盖 9 小时以后的第一页）：

.. code-block:: text

   Out[54] · 32534.6 s · 还在跑 · 过了预计的 190 s · 接着等用 wait:

日志里也是两只钟，字段名却是同一个 ``seconds``（2026-12-23，kernel 7 的同一格）：

.. code-block:: text

   cell.request   ticket=cell-78 seconds=126.691    （单调钟）
   cell.finished  ticket=cell-78 seconds=5528.256   （墙上的钟，中间合盖 90 分钟）

守护者日志 2026-12-03 到 24 日共 56,116 格，超过 30 分钟的恰好 10 格，格格跨过一段睡眠，合计 28.7 小时，占全部格子总时长（165.0 小时）的 17%。12-24 18:55 那次睡醒以后，
两位 Agent 各自跑了 ``date; uptime; ps`` 去查机器是不是睡过。

结束的那一行只写结束的时刻与 ``seconds``，不写开始。workbench 的 ``.aktant/hindsight`` 于是拿结束减 ``seconds`` 倒推开始，它的说明书还得写一句“机器睡着的那一段也算在里面”。

## 原因

``keeper/kernel.py`` 的 ``_seconds`` 与 ``observer/page.py`` 的 ``Wakeup._seconds`` 拿两个墙上时刻相减当时长（读代码得出，与现象相符）。页面工程的 ``took.tsx`` 同样。

拿三次开机的系统日志（每条带墙上与单调两只钟）重放 12-20 以后的 6,563 格：现在有 8 格的耗时与单调钟量到的差 5 秒以上，减去跨过的跳以后一格也没有。

## 修复要守住的

* 开始与结束的时刻照旧是真实的墙上时间，不为了让减法成立去挪它们。
* 只把睡着的从 ``seconds`` 里减掉、不写开始，倒推的人就悄悄推错：上面那一格会从 19:01:07 变成 20:31:09。两样要一起给。
* 醒来以后才开始的，不能把刚过去的那一觉算进它。原型里把一跳记在发现的那一刻，就错在这里。
* 平常的格子多不出一个字：没睡过的那一行，不写睡了多久。

## 采纳

:采纳: 2026-12-24，小汤

要做：设计在 docs/explanation/keeper.rst 的“时刻用墙上的钟，时长不算睡着的那一段”与 docs/explanation/logs.rst 的“每一件事的三样时间”。小亮 2026-12-24 看过方向。

## 解决

:提交: ``ad38cbb``

做成在 ``504413d``，审出一处修在 ``f057f90``，请人找茬以后修在 ``ad38cbb``。耗时减去电脑睡着的那一段；日志每一行写 ``started``、``seconds``、``asleep``；每一觉另记一条 ``host.slept``。读日志的 hindsight 同时跟上
（workbench ``9e5e4d15f``、``d3406547b``）。

上文写“合盖”的几处说得不准：那几次都是休眠。合上盖子进哪种状态看电脑的设置，低电量待机时 WSL 照跑，不算睡着。概念在 ``docs/explanation/keeper.rst`` 的“时刻用墙上的钟，时长不算睡着的那一段”，
量钟的办法与数据在 ``spikes/02-clocks-across-sleep/REPORT.md``。

测试在 ``tests/keeper/test_sleeps.py``、``tests/seams/test_asleep.py``、``tests/contract/test_clocks.py``、``tests/observer/test_conditions.py`` 与页面的 ``duration.test.ts``：随机的四十天、真守护者走一遍都在里面。
单调钟真的会不会停，测试看不见，靠重跑那份 spike，与 hindsight 把两边记的睡眠摆在一页上。

没做完的另开：``loommux#070`` 进程树认不出成员，``loommux#071`` 刚醒时用过的会被自动回收。还没有上线，要重启守护者。
