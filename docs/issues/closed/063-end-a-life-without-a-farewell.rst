# 063 收 kernel 是一刀切：里面的每一样都备好了收场，却没有机会跑

:发现: 2026-12-23，小汤，查 browsework#013（自起的 Chrome 在 kernel 回收后还活着）时；小亮问能不能像 shellwork 那样先通知、等一会儿、再强制
:代码版本: ``c622599``
:性质: 缺陷
:来自: browsework
:影响: 重启、回收 kernel，停守护者的人：没写完的文件丢字，临时目录留下，子进程没有机会道别，挪了 cgroup 的进程漏收
:涉及: ``src/loommux/keeper/process.py:231-241``、``src/loommux/keeper/process.py:287-304``
:相关: browsework#013 从那里查过来的

## 现象与复现

在一台子 kernel 里铺开几样平常会用的东西：一个 ``atexit``，一个写了一行、还没 ``close`` 的文件，kiteline 里用 Puppeteer 起的 Chrome，一个接到 SIGTERM 会花
0.2 秒道别的 shellwork 作业，与同样会道别、用 ``start_new_session`` 起的 ``Popen``。然后真的收掉它。2026-12-23，loommux c622599，WSL2，机器闲着：

.. list-table::
   :header-rows: 1

   * - 收法
     - atexit
     - 没写完的一行
     - shellwork 作业道别
     - 自开会话的 Popen 道别
     - 漏掉的 Chrome
   * - 现在：写 ``cgroup.kill``
     - ✗
     - 丢了
     - ✗
     - ✗
     - 1
   * - 只发 ``shutdown_request``，再收
     - ✓
     - ✓
     - ✓
     - ✗
     - 0
   * - 整个 cgroup 先收到 SIGTERM，再收
     - ✗
     - 丢了
     - ✓
     - ✓
     - 0
   * - 打断，``shutdown_request``，给余下的 SIGTERM，再收
     - ✓
     - ✓
     - ✓
     - ✓
     - 0

最后一种要多久：空的 kernel 0.15 秒；铺满的，kernel 自己走 0.55 秒，余下的再 0.21 秒；吞掉中断的死循环，等满期限（试的是 3 秒加 1 秒）再强收，也不漏。

再问了几种（都先发 SIGINT，再发 ``shutdown_request``，等 3 秒）：

* 不先打断，前台正 ``time.sleep(60)``：3 秒里不走。先打断：0.52 秒走完。
* 一眼正在子壳里死循环或 ``sleep``：``atexit`` 跑了，进程不退，等满期限。
* 有一个不结束的普通线程：``atexit`` 也轮不到（Python 退出时先等它），等满期限；守护线程不碍事。
* 协程监视里的 ``finally`` 不跑：事件循环停下时任务没有被取消。
* 守夜人不受影响：ipykernel 退出时只给自己进程组里的后代发信号，守夜人在自己的会话里。
* kernel 自己退出以后，连接文件还在。

## 原因

``KernelProcess.stop`` 与 ``restart`` 先 ``_reap()``（SIGKILL），再 ``shutdown_kernel(now=True)``。jupyter_client 的缺省（``now=False``）正是先打断、请它退出、
等一半期限发 SIGTERM、再等一半发 SIGKILL，这里跳过了。设计文档把“一个不剩”论证得很细，没有写为什么不先请它们停下；``testing.rst`` 提过一次
“停 kernel 前先优雅关闭”，否掉的是“为了覆盖率”这个理由。

漏掉 Chrome 是另一件事叠在上面，见 browsework#013：它把自己挪出了这一生的 cgroup。先道别时，它的主人（Node）关掉了它。

## 修复要守住的

* 一个不剩照旧：道别不管成没成，最后都收边界。
* 有上界：不听劝的，期限一到就强收。几台一起收时各等各的，不排队。
* 等着这些格子与监视的人照旧当场醒来，不等道别。
* 已经自己退出的（``dead``）、拉起到一半的，不必请 kernel 退出，不能因此多等。
* 进程树那种边界靠父子关系认成员：kernel 先走，用新会话起的后代就过继走了，认不出。道别不能让它收得比现在少。
* 拿进程号发信号的每一处，照“号是身份：被指着时不再发”。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/063-end-a-life-without-a-farewell.rst``）

重启、回收与守护者退出，收边界以前先道别：打断前台那一格，请 kernel 退出（至多 3 秒），再请余下的停下（SIGTERM，至多 1 秒），然后照旧收边界。次序与来由在
``docs/explanation/life.rst`` 的“收掉以前先道别”；收完记一条 ``kernel.ended``。

做的时候又撞见两件，都在 ``in_kernel/lifeline.py`` 里接应：ipykernel 答应 ``shutdown_request`` 以后先等自己进程组里的后代一个不剩，一个没人收尸的
``Popen`` 就让它等过期限，``atexit`` 轮不到，所以关掉它这一段，后代由守护者收；它停下线程时前台那一格还没发完回执，会往终端打上百行回溯，所以先等那一格收完尾。

2026-12-23 照记录里的那几样再铺一遍（另加一个同进程组里的普通 ``Popen``），真的收掉：四种收场都跑到，Chrome 一个不漏，Puppeteer 的 profile 也删了，
0.55 秒；空的 kernel 0.11 秒。协程监视里的 ``finally`` 仍不跑，写在那一篇的“边界”里。

新增的测试在 ``tests/keeper/test_process.py``（两种边界下的回收、重启、前台占着、不听劝的、已经退出的、几台同时、道别出错照样收）与
``tests/platforms/test_process_tree.py``（kernel 先走以后仍认得出它的后代）。
