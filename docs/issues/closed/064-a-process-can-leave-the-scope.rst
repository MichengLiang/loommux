# 064 “没有特权出不去”不成立：同一个使用者的进程请 systemd 就能搬出这一生的 cgroup

:发现: 2026-12-23，小汤，查 browsework#013 时盯着 Chrome 启动
:代码版本: ``7a46b03``
:性质: 缺陷
:来自: browsework
:影响: 照这句话推断“写了 cgroup.kill 就一个不剩”的人；新版 Chrome 起的浏览器实际上漏收，看板的内存也少算它
:涉及: ``docs/explanation/life.rst:25``、``docs/explanation/life.rst:71-73``、``src/loommux/platforms/systemd_scope/keeper.py:28``
:相关: loommux#063 先道别以后，这样的进程多半由它自己的主人收

## 现象与复现

2026-12-23，systemd 255，Chromium 1255。在一台 kernel 里起 Chrome，每 2 毫秒读一次 ``/proc/<pid>/cgroup``：

.. code-block:: text

     0 ms  run-r2247398b8cd94e4795b10cc63a819103.scope      （这台 kernel 的）
   135 ms  app-org.chromium.Chromium-1001693.scope          （它自己的，15 个进程都在）

``DBUS_SESSION_BUS_ADDRESS`` 指到不存在的地方时，它一直留在 kernel 的 scope 里。不只是 Chrome，任何进程都行，不要 sudo：

.. code-block:: sh

   sleep 30 & busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager \
     StartTransientUnit 'ssa(sv)a(sa(sv))' look-$!.scope fail 1 PIDs au 1 $! 0

## 原因

搬不搬得动，看写不写得了两边的 ``cgroup.procs``。kernel 的 scope 与新开的 scope 都在 systemd 用户实例的委派子树里，归同一个使用者；请用户实例开一个新的
临时 scope 并把自己放进去，它就照办。Chrome 的程序里有 ``StartTransientUnit`` 与 ``app-$1-$2.scope`` 这两串字，搬家由它自己发起；为什么这样做没有去翻
它的源码，推断是照桌面的约定让系统按 scope 认出应用。

cgroup 记的是谁属于哪一组，不拦换组。真的出不去要另外的东西，例如 PID 命名空间。

## 修复要守住的

* 说准：派生的进程缺省留在这一生的 cgroup 里，换进程组、会话、父进程都不影响；自己请 systemd 搬走的收不到。
* 收不收搬走的，写明白，并说为什么。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/064-a-process-can-leave-the-scope.rst``）

说准了：派生的进程缺省留在这一生的 cgroup 里，换进程组、会话、父进程都不影响；自己请 systemd 搬走的，边界收不到，看板也不算它的内存。改在
``docs/explanation/life.rst`` 的约束表、“一生一个 cgroup”与“边界”，规格的“收束与所有权”，``systemd_scope/keeper.py`` 与 ``platforms/keeper.py`` 的说明。

不另外去收搬走的：有的是使用者特意请 systemd 放出去的，从进程树上分不出（同一篇的“考虑过、因何不取”）。先道别以后（loommux#063），这样的进程由它自己的主人收，
2026-12-23 实测 Puppeteer 起的 Chrome 不再漏下。请停下的那一步发信号以前核对它还在不在这个 cgroup 里，搬走的不打扰，由
``tests/keeper/test_process.py`` 的 ``test_a_scope_asks_only_those_still_inside`` 守着。
