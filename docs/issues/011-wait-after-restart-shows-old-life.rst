# 011 重启以后 wait 主壳当场交回上一生的最后一格

:发现: 2026-12-01，小汤，架构整理第 6 项实测监视指南时
:代码版本: ``619a9c0``
:影响: Bash 与 MCP 的 Agent 重启以后 wait，以为新一生已经就绪、那一格是新一生的
:涉及: ``src/kernel_wait/keeper/kernel.py``

## 现象与复现

``restart`` 以后接着 ``wait``（等主壳），当场交回上一生的最后一格，第一行的格子号是上一生的；两秒以后新一生已经空闲，再
``wait`` 仍是那一页。读的人照“申请以后接着等，wait 等过启动”的习惯，会以为新一生已经就绪、而那一格是新一生交的。

新起的守护进程上（2026-12-01，kernel-wait ``619a9c0``）：

.. code-block:: text

   $ kernel-wait cell howto <<< "print('last of old life')"
   In [3] · 3 ms:
   last of old life
   $ kernel-wait kernel howto restart
   {"value":null}
   $ kernel-wait wait howto --wait 60 --silence 60
   In [3] · 3 ms:
   last of old life
   $ sleep 2; kernel-wait wait howto --wait 60 --silence 60      # 新一生早已空闲
   In [3] · 3 ms:
   last of old life

看板上这一行 ``launch`` 已经加一，``cell`` 仍是重启前那一格的票号。

## 原因

实测加读规格：这是照规格的行为，不是实现偏了。“最近一格”的槽位与票号重启不清（规格“对象 kernel”：票号“重启不归零”），
``wait`` 等的是“主壳此刻的这一格”（规格“门”的路由表），上一生那一格早已结束，所以当场醒来。规格“醒来那一页”另有
“``wait`` 等主壳而主壳上没有格子时……闹钟先响时 ``kernel 还在启动``、``kernel 还在重启``”：本意是等主壳要等过启动与重启，
可只要上一生交过格子，就走不到这一句。

## 要谁定什么

这是语义的选择，要小亮定（或在设计里推定）：重启以后，“主壳此刻的这一格”是上一生留下的那一格，还是“这一生还没交过格子”？

* 若是后者：重启时清掉槽位（票号照旧不归零），``wait`` 就等过重启，醒来是 ``kernel 空闲，这一生还没交过格子``；上一生的那一格
  只在等它票号的人那里（已有 ``lost`` 与“取自历史”的规则）。
* 若是前者：那一页要说明它属于上一生，命令行与 MCP 的指南写明重启以后怎么等新一生（例如 ``wait`` 带一个等空闲的说法）。
