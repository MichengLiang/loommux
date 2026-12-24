# 010 在看一眼里取消监视不生效，要等主循环因为别的事醒来

:发现: 2026-12-01，小汤，架构整理第 6 项实测监视指南时
:代码版本: ``478e5c3``
:性质: 缺陷
:影响: 前台忙着时取消不了监视：看一眼是那时唯一的入口
:涉及: ``src/kernel_wait/in_kernel/watches.py:49``

" in c][-1]
exec(raw[raw.index("body10 = r):raw.index(

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/010-watch-cancel-from-glance.rst``）

``Watch`` 记下登记它时所在的事件循环；``cancel()`` 在同一个循环里调用时当场取消，在别的线程（看一眼的子壳）里调用时经 ``call_soon_threadsafe`` 送回那个循环并叫醒它。新增 ``tests/test_watches.py`` 的 ``test_a_watch_cancelled_from_a_look_ends_without_anything_else_waking_the_main_loop``：监视等 ``anyio.sleep_forever()``（闸门每 10 毫秒叫醒主循环，取消会搭它的便车，复现不出），在看一眼里取消、此后不交任何格子，等它的人以 reached 醒来、状态 cancelled；修复之前它等满 20 秒以 quiet 醒来。
