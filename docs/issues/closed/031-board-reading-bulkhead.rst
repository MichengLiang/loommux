# 031 看板的读数一处出错，看板的来源就坏了：rounds() 不接平台 usage() 抛出的异常

:发现: 2026-12-10，小汤（分身），在 CI 的 macOS 机器上把看板内存试改成 uss 时
:代码版本: ``54a1279``
:影响: 平台的 usage() 抛出没接住的异常时，看板的来源坏掉，之后的请求等满超时、守护者停不下来；Linux 上没撞上，macOS 取 rss 时撞上的可能小但不是零
:涉及: ``src/loommux/keeper/readings.py:53``、``src/loommux/keeper/application.py:92``
:相关: loommux#029 的 macOS 译本（platforms/macos/keeper.py 的 usage）

## 现象

2026-12-10 在 CI 的 macOS 26 机器上把 macOS 译本的看板内存试改成 uss（``platforms/macos/keeper.py`` 的 ``usage()`` 里 ``memory_info().rss``
换成 ``memory_full_info().uss``，没有合进 main），临时分支上的一次 run（48556666797，跑完读过以后删了）：``tests/platforms/macos`` 18 条里
4 条失败、1 条报错，用了 223 s（平时 18 s）。

* ``test_keeper.py`` 里 CPU 那一条：``usage()`` 冒出 ``RuntimeError: mach_vm_region(VM_REGION_TOP_INFO) syscall failed``。
* ``test_life.py`` 的模块级守护者：第一条（看板有读数）过了以后，``loommux kernel <名字> snapshot``、``loommux daemon create`` 都等满 50 s
  超时；收尾时 ``loommux serve`` 收到 SIGINT，50 s 也没有停下。

## 原因

读码：``keeper/readings.py:53`` 的 ``rounds()`` 在线程里调平台的 ``usage()``，没有接它抛出的异常；``rounds()`` 是看板的来源
（``keeper/application.py:92`` 的 ``runtime.attach``），异常冒出去，来源就坏了。之后的请求等满超时、守护者停不下来，是由这一处推断的：
那一次没有拿到守护者的日志与栈。

Linux 原文没碰到：``platforms/linux/keeper.py`` 的 ``usage()`` 自己接住 scope 已经被收走（读 cgroup 文件的 ``FileNotFoundError``），读 cgroup
文件没有别的失败会在这里出现。macOS 的译本取 rss（``proc_pidinfo``），读不到的成员走 ``NoSuchProcess``、``AccessDenied``，被
``_UNREADABLE`` 接住；撞上的可能小，但不是零：psutil 在成员变化途中的其余读数也可能抛出没有换成这两种的异常。

uss 那条路怎样抛（读码，psutil 7.2.2 的 ``psutil/arch/osx/proc.c`` 的 ``psutil_proc_memory_uss``）：先 ``task_for_pid``，再逐段
``mach_vm_region``，返回值既不是 ``KERN_SUCCESS`` 也不是 ``KERN_INVALID_ADDRESS`` 时抛 ``RuntimeError``；``_psosx.py`` 的 ``wrap_exceptions``
只把 ``ProcessLookupError``、``PermissionError`` 换成 ``NoSuchProcess``、``AccessDenied``。成员 exec（旧的 task 端口作废）或退出途中就是
这种情形：CPU 那一条测试里，读的时候“kernel”刚拉起子进程。看板内存最后留在 rss（:doc:`/explanation/platforms` 的“考虑过、因何不取”）。

## 修复要守住的

* 舱壁：一台的读数出错只淹这一台。``usage()`` 抛出时，这一轮这一台没有读数（与边界已经没了时一样），看板的来源接着读别的，下一轮
  再读它；异常带上 kernel 的名字记进日志，不冒进守护者的任务组。
* 读数出错以后，守护者照样应答、照样停得下：测试用一个 ``usage()`` 抛异常的边界替身，断言别的 kernel 的读数照常更新，
  ``loommux serve`` 收到 SIGINT 按时退出。
* 接的是“这一台这一轮读不到”，不为某个平台的某种异常开口子：Linux 原文里不出现 macOS 的 ``RuntimeError``。

跨平台的那张桌面（loommux#029）没有修它，留给它自己的一包。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/031-board-reading-bulkhead.rst``）

逐台接住（``src/loommux/keeper/readings.py`` 的 ``_usage``）：哪一台的 ``usage()`` 抛了异常，这一轮只少它一台，看板留着它上一次的读数，下一轮再读；开始读不出时写一条
``kernel.unread``（kernel、launch、回溯），读出来过再坏才再写。不认异常的种类。设计在 ``docs/explanation/keeper.rst`` 的“一台出错，只淹这一台”。

与正文不同的两处，都是 2026-12-14 在 Linux 上实测的：

* “之后的请求等满超时、守护者停不下来”没有复现。看板的来源坏掉以后，读数停在那一刻，kernel 与命令照常；``loommux serve`` 收到 SIGINT 半秒退出，只是以 1 退出、写成
  ``crash``。现在以 0 退出。
* “Linux 上读 cgroup 没有别的失败”不对：文件打开以后 scope 才被收走，读与写报的是 ``ENODEV``，不是 ``FileNotFoundError``。``Scope.usage`` 与 ``Scope.reap`` 现在把
  两种都当作已经收走了，别的 ``OSError`` 照抛。

新增 ``tests/test_readings.py`` 四条：一台读不出时别的照常更新、日志只在开始坏时写；真的 scope 在打开与读写之间被收走；别的失败不当成收走了；每一台都读不出的
``loommux serve`` 照常干活、以 0 退出。
