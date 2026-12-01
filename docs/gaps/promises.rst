# 规格的承诺：没有证据的与像是没做到的

:代码版本: ``4449bfe``
:勘察: 2026-12-01，小汤，kernel-wait 架构整理第 6 项（承诺清单）
:对照: ``docs/reference/spec.rst``、``tests/``、``src/kernel_wait/``

规格 ``docs/reference/spec.rst`` 的 25 节里，三位审计员各领几节，逐句拆成承诺，读测试函数体找断言它的测试（2026-12-01）。
这份报告收下他们找出的没有证据、或代码像是没做到规格的那些，按风险从高到低。规格文字写错而代码是对的几处，另在一个提交里
改规格；“电脑睡一夜，醒来那一刻就收”是设计要回答的问题，另开问题记录。下面两条操作指南的缺口来自 5.3 两位扮读者的伙伴。

每一条动手之前先复现：没有证据不等于代码错了，补的可能只是一条测试。

## _died 不避让正在回收

:设计: ``docs/reference/spec.rst`` ``kernel 对象::进程状态``
:涉及: ``src/kernel_wait/keeper/kernel.py:420-428``

规格说 stopping 时什么都不能按，回收收完进程以后对象结束。``_ready`` 与 ``_failed`` 在 stopping 时不改状态，``_died`` 无条件改成 dead（读代码）。推断：回收已经提交、监督还没撤下退出的监听时进程恰好自己退出，状态从 stopping 退回 dead，回收的守卫重新放行，监督读到的也不再是 stopping。没有复现过。

## 自动回收的分钟数不小于 1 没有证据

:设计: ``docs/reference/spec.rst`` ``筛选``
:涉及: ``src/kernel_wait/keeper/selection.py``

规格说 idle_minutes、away_minutes 取不小于 1 的整数。没有测试走过 0 或负数（审计）。0 存成策略就是一开就收，正是 TimelessPolicyError 要挡的事；挡不挡全看 Hypermorph 是否校验 Filter 上的约束，没有测过。

## 回收器与连带回收遇到守卫拒收

:设计: ``docs/reference/spec.rst`` ``对象 daemon::自动回收``
:涉及: ``src/kernel_wait/keeper/recycling.py``、``src/kernel_wait/keeper/application.py``

规格说回收器与连带回收被拒（OperatedSinceError，或守卫“已经在回收”）就放下。测试只走过 OperatedSinceError 与对象已经不在（test_recycling::test_a_refused_recycle_is_dropped）；守卫的 CommandUnavailableError 没有走过。推断：两者都跑在守护者的任务组里，漏接一个异常会带倒整个守护者。

## 守护者正常退出时的收尾没有证据

:设计: ``docs/reference/spec.rst`` ``收束与所有权``
:涉及: ``src/kernel_wait/keeper/process.py``、``src/kernel_wait/keeper/application.py``

规格说守护者退出时先收进程、再结束对象、最后删通信目录与这一生的历史库，观察者读到最终状态后正常结束。测试只证明了进程被收（test_reaping::test_the_daemon_leaving_reaps_every_kernel_life）；删目录、删历史库、观察者读到 ended 与这个次序都没有测试。SIGKILL 那条由守夜人删目录有测试。

## kernel-wait serve 总带 MCP 门没有证据

:设计: ``docs/reference/spec.rst`` ``kernel-wait 规格::MCP 门``
:涉及: ``src/kernel_wait/serving.py``

规格说 kernel-wait serve 总带着 MCP 门，会话管理进入期之外 /mcp 回 503。test_mcp 自己装配门与守护者，生产入口 serving.py 这条路没有测试。

## MCP 的按住随回收松开、不按旧的一生

:设计: ``docs/reference/spec.rst`` ``kernel-wait 规格::MCP 门``
:涉及: ``src/kernel_wait/door/mcp/sessions.py``

规格说默认的那一台被回收或结束时按住随之结束，默认记下的那一生已经不在时不按，守护者收尾时先结束会话、松开按住再收 kernel。门上的 attend 有对应测试（test_door::test_a_recycled_kernel_ends_its_holds…），MCP 走自己的一段，没有测试；test_mcp 的收尾那条只断言不挂住。

## 重启时进程起不来、failed 以后自救

:设计: ``docs/reference/spec.rst`` ``kernel 对象::进程状态``
:涉及: ``src/kernel_wait/keeper/kernel.py``

规格说重启时进程起不来变成 failed，failed 时可以 restart 与 recycle。没有测试走过重启失败，也没有测试在 failed 上按 restart 或 recycle（审计）。

## 各状态的守卫与被拒不写最后操作

:设计: ``docs/reference/spec.rst`` ``kernel 对象::命令``
:涉及: ``src/kernel_wait/keeper/kernel.py``

规格列出每个状态能按哪些命令、拒绝的原话，并说被守卫拒绝时不写 touched。restarting、stopping 时 submit 与 look 被拒，starting 时 restart 被拒，正在重启、正在回收两句原话，被拒不写 touched，都没有测试（审计；history 一侧测过）。

## interrupt 时进程已经不在

:设计: ``docs/reference/spec.rst`` ``kernel 对象::命令``
:涉及: ``src/kernel_wait/keeper/kernel.py``

规格说进程恰好已经不在时 interrupt 什么都不做。只靠一行 suppress(ProcessLookupError)，没有测试。

## cgroup 守卫在就绪路径上的 failed 分支

:设计: ``docs/reference/spec.rst`` ``kernel-wait 规格::kernel 进程``
:涉及: ``src/kernel_wait/keeper/process.py``

规格说读到的 cgroup 必须是一个 scope 且不是守护者自己的 cgroup，否则这一生以 failed 结束。拉起到一半的那条路被 test_reaping 间接守着；就绪路径上读错以后以 failed 结束的分支没有测试。写错一个 cgroup，cgroup.kill 收掉的是守护者与它周围的一切。

## kernel 进程的环境：PYTHONUNBUFFERED

:设计: ``docs/reference/spec.rst`` ``kernel-wait 规格::kernel 进程``
:涉及: ``src/kernel_wait/keeper/process.py``

规格说 kernel 进程的环境带 PYTHONUNBUFFERED=1。没有测试；去掉它，格子里起的 Python 子进程块缓冲输出，静默闹钟会误报没有动静。

## create 省略工作目录与相对路径

:设计: ``docs/reference/spec.rst`` ``对象 daemon``
:涉及: ``src/kernel_wait/keeper/daemon_object.py``

规格说 cwd 省略时取守护者此刻的工作目录、相对路径按它解析。已有的 cwd 测试走 kernel 里的 Kernels.create，它在客户端先解析好路径；命令行、门与 MCP 不写 cwd 时走的守护者这条路没有测试。

## heartbeat 对不是开着的 kernel 拒收且什么都不改

:设计: ``docs/reference/spec.rst`` ``对象 presence``
:涉及: ``src/kernel_wait/keeper/presence.py``

规格说 heartbeat 的对象不是开着的 kernel 时抛 NotAKernelError、什么都不改。测过 nobody、board、presence；daemon 与正在回收的 kernel 没测，“什么都不改”没有断言。

## 监视里跑长时间外部命令没有示范

:设计: ``docs/how-to/kernel-side.rst`` ``登记监视``

两位扮读者的伙伴（5.3）都卡在这里：示例里的 run_tests() 没有定义，正文说长时间的同步工作放进线程或子进程，可线程里的打印归到最近一次请求（规格的边界），读者不知道怎样写一个输出留在监视名下的长任务。没有实测过可用的写法。

## Bash 工具里挂着的 attend

:设计: ``docs/how-to/command-line.rst`` ``看一眼、翻历史、中断``

命令行指南教 ``kernel-wait attend build &``。Bash 工具一次调用结束以后这个后台进程还在不在，没有实测；不在的话，只有 Bash 的 Agent 照着做，按住一调用完就松开了。
