# 044 四条测试各白等 10 秒：格子在等一个不会结束的监视

:发现: 2026-12-14，小汤，设计测试体系时看最慢的几条
:代码版本: ``55a035f``
:性质: 缺陷
:影响: 跑测试的人：180 条要起真 kernel 的测试合计 336 秒，其中 40 秒是白等
:涉及: ``tests/test_watches.py``、``tests/test_interrupt.py``

## 现象与复现

最慢的六条里有四条停在 10.9 到 11.5 秒：

* ``test_watches.py``：``test_a_cancelled_watch_ends_cancelled_and_wakes_whoever_waits_for_it``、
  ``test_a_name_still_running_is_refused_and_the_refused_coroutine_is_closed``、
  ``test_a_watch_cancelled_from_a_look_ends_without_anything_else_waking_the_main_loop``；
* ``test_interrupt.py``：``test_an_interrupt_ends_the_foreground_cell_and_spares_what_a_watch_started``。

把每一次请求的结局记下来看，全套测试里只有这四条，各有一次 ``cell`` 等满 10 秒，以 ``quiet`` 或 ``timeout`` 回来。

## 原因

它们先交一格登记一个监视，再去取消它、中断别的。格子会等它登记的普通监视，这个监视有意不结束，于是等满静默闹钟。测试只断言了格子的 ``status``
是 ``ok``，没有看醒来的原因，所以一直是绿的。

## 试过的

在副本里给前三条的登记加上 ``remind=600``，说清“此刻不等它”：11 秒变成 1 秒，断言全过。第四条同一个写法，没有试。

## 修复要守住的

* 改的是测试怎样说，不动产品的规矩。
* 每一次 ``cell`` 为什么醒来，测试要么断言，要么不可能是闹钟响：怎样让它当场露出来，见 loommux 的测试体系那一份愿望里的“时间”。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/044-tests-wait-out-the-silence.rst``）

四条登记监视的那一格都写 ``remind=600``：此刻不等它。每一处同时断言 ``reason == "reached"``，以后再被闹钟叫醒，红的就是这一行。产品没有改。

8 个 worker 下各从约 11 秒降到：取消的监视 1.3 秒，同名再登记 1.2 秒，从看一眼里取消 1.1 秒，中断放过监视起的进程 1.1 秒（记录里没试过的第四条，
同一个写法）。别处的 ``cell`` 怎样当场露出“被闹钟叫醒”，仍在 loommux#045 的“时间”里。
