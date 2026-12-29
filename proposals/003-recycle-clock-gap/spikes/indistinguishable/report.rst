# 两只钟能区分睡前最后一次操作和醒后第一次操作吗？

:做于: 2026-12-29，小圈
:代码版本: ``56fe5f9``
:对象: loommux bb027d0 的 Sleeps 与 due；模拟 WSL 冻结

## 怎样重跑

在工作台 Python 中运行，不到一秒。横轴是客户机执行时间，操作在第 0 秒。A 在第 10 秒冻结，恢复后 5 秒校时；B 在第 −5 秒冻结，恢复后 20 秒校时。冻结都是 9 小时。冻结期间没有采样。

.. code-block:: python

   from datetime import UTC, datetime, timedelta

   from loommux.contract.clocks import Reading
   from loommux.keeper.housekeeping.selection import Sight, due
   from loommux.keeper.kernel_object.sleeps import Sleeps

   origin = datetime(2026, 12, 25, tzinfo=UTC)
   policy = {'undeclared': {'idle_minutes': 240, 'away_minutes': None, 'running': 'exclude'}}

   def observe(freeze: int, lag: int):
       jump = freeze + lag
       ticks = [Reading(origin + timedelta(seconds=i, hours=9 if i >= jump else 0), 100 + i)
                for i in range(-20, 16)]
       book = Sleeps(iter(ticks).__next__)
       for _ in ticks[1:]:
           book.notice()
       rows = {'1': Sight(origin, False, 'idle')}
       return ticks, book.all, due(rows, policy, ticks[-1].wall)

   print(observe(10, 5) == observe(-5, 20), observe(10, 5)[1:])

## 结果

结果为 True。两次记录的睡眠都从 00:00:14 到 09:00:15，差额 32,400 秒；两次 ``due`` 都选中 1 号。实际距最后操作，A 为 9 小时 15 秒，B 只有 15 秒。把旧钟时间线距校时点 1、12.5、59、60、61、300、14,400、18,000 秒的记录分别代入，试算只对最近 60 秒补 9 小时：前四个保留，后四个入选，界外一秒就不受保护。

## 说明不了什么

这是输入完全相同的构造，不是两晚实测，也不意味着 20 秒是真实延迟。探针只运行筛选，不执行回收。它否定的是仅凭现有观测精确分辨两种经历，不否定独立信号的可能性。
