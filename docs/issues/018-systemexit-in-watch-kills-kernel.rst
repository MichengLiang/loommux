# 018 监视里抛 SystemExit，整台 kernel 进程随之退出

:发现: 2026-12-02，小汤，日志实现 2 验证评审悬置的悬 1 时
:代码版本: ``fd712d5``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:影响: Agent 在监视的协程里写 sys.exit() 或 raise SystemExit，整台 kernel 连同前台、子壳与别的监视一起没了；守护者的日志要到 kernel.died 落地以后才看得到
:涉及: ``src/kernel_wait/in_kernel/watches.py:174``

## 现象与复现

在临时守护进程上（kernel-wait ``fd712d5`` 之后、日志实现 2 的工作树），申请 ``probe``、等它空闲，交一格::

    async def leave(): raise SystemExit(3)
    watches.start("leave", leave())

这一格照常交回 ``<Watch 'leave' running>``。一秒以后再交任何一格、看任何一眼，都被拒：
``submit is unavailable: kernel 的进程已经退出：restart 或 recycle``。kernel 进程没了，前台、监视、子壳一起没了。

普通格子里 ``raise SystemExit(3)`` 或 ``sys.exit(3)`` 不会这样：IPython 接住它，只在输出里说一行 ``SystemExit: 3``。
写在监视里的协程，读者没有理由以为它会杀掉整台 kernel。``KeyboardInterrupt`` 同理（推断，未测：从源码看走同一条路）。

## 原因

* 实测：上面的复现。
* 源码：``in_kernel/watches.py`` 的 ``_run`` 只 ``except Exception``，``SystemExit`` 不是 ``Exception``，穿过 anyio 的任务组
  冒到根任务 ``kernel-wait watches``；CPython ``asyncio/tasks.py:327`` 对任务里抛出的 ``KeyboardInterrupt``、``SystemExit``
  先记在任务上，再重新抛出事件循环。ipykernel 的事件循环于是停下，进程退出。
* 评审（桌面 4b35b323 的悬 1）原来推断的是“只带走 ``_serve`` 任务，之后 ``start`` 无人消费”；实测比这重。

## 修复要守住的

* 监视里抛 ``SystemExit``、``KeyboardInterrupt``，kernel 进程活着：结局是 ``error``，回溯（或 IPython 那样一行
  ``SystemExit: 3``）进这个监视的输出，等它的人照常醒来；之后的格子、一眼与新登记的监视照常。
* 取消照旧往外传：anyio 的取消异常不能被这一处接住。
* 测试照上面的复现写：登记一个抛 ``SystemExit`` 的监视，等它结束，再交一格能执行。
