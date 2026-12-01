# 只有一个 Bash 时：命令行

``kernel-wait`` 是一位信使：手里只有一个 Bash 工具的 Agent、终端前的人、脚本，都用它领 kernel、交格子、等结果。每次调用
是一个新进程、一个请求，什么都留不住，所以每次带上 kernel 的名字；守护者不在默认地址时，再带上 ``--url``（写在子命令前面）。
等待发生在守护者的门里，命令行只把话递过去、把那一页带回来，一次调用几十毫秒。能力与 IPython 里的句柄是同一份，各条命令的
参数与说明以 ``kernel-wait <命令> --help`` 为准。

在 kernel-wait 的 kernel 里起的命令行（格子里的 ``!kernel-wait …``，或 kernel 里跑着的一个只有 Bash 的 Agent）不用带
``--url``：守护者拉起每一生时把自己的地址与这个 kernel 的名字写进了环境（``KERNEL_WAIT_URL``、``KERNEL_WAIT_NAME``），命令行
默认连的就是托管这个 kernel 的守护者，署的是这个 kernel 的名字。写了 ``--url``、``--caller`` 时以写的为准。
守护者没有交出地址时（IPython 里托管而没把门的地址交给它），kernel 里的命令行不退回默认的 8811：那里可能是另一个守护者。
这时它以 1 退出、说清缘故，要连哪一台就写 ``--url``。

## 一轮从头到尾

守护者开着（没开就 ``kernel-wait serve``，默认听 ``127.0.0.1:8811``）。领一个 kernel，等它启动好：

.. code-block:: sh

   kernel-wait daemon create --name build --cwd /path/to/project   # --cwd 省略时取守护者的工作目录
   kernel-wait wait build          # 等它启动好；醒来就能交格子

要一台随它回收的孩子，申请时写 ``--parent``：``kernel-wait daemon create --name stats --parent build``，它的身份是
``build/stats``，此后每条命令都写这个完整的身份。

交一格并等。代码从 stdin 送进去，heredoc 写多行不用和引号较劲；格子头写在源码第一行，与在 IPython 里写的一样：

.. code-block:: sh

   kernel-wait cell build <<'EOF'
   %%kernel_wait --wait 260 --silence 35
   import time
   for epoch in range(3):
       time.sleep(60)
       print("epoch", epoch)
   EOF

格子头的选项也可以写在命令行上：``kernel-wait cell build --wait 260 --silence 35 <<'EOF' …``。两处只写一处，同一个说法两处
都写了是用法错（``--full-output`` 例外：它只有一种意思，哪一处写了都算）。一行的代码用 ``--source``：
``kernel-wait cell build --source 'print(1)'``。

不写闹钟时两个都是 10 秒，命令最多 10 秒就回来。闹钟定在 Bash 工具自己的超时以内：工具先到点，这一次调用就被结束，那一页
也就丢了；没跑完就再 ``wait``。

stdout 就是醒来那一页，与 IPython 里显示的 ``Wakeup`` 逐字相同。第一行是这一格的全部元信息：``In [1] · 47.3 s:`` 是跑完了，
下面是它的输出，原样，出错时回溯就在里面；``In [1] · 10.0 s · 还在跑:`` 是闹钟先响，下面是最后几行。还在跑就接着等，
不用带票号：

一格 ``display`` 的图在这一页上是它的占位符（``<Figure size 640x480 with 1 Axes>`` 这样的一行）：终端只读得到字。要看图，
开 kernel-wait 的页面，或经 MCP 门。

.. code-block:: sh

   kernel-wait wait build --wait 600 --silence 60   # 等主壳此刻的这一格

## 等监视

登记监视的格子很快就结束；要等监视，交的时候点名，或者之后再等：

.. code-block:: sh

   kernel-wait cell build --watch test --wait 900 <<'EOF'
   watches.start("test", run_tests());
   EOF

   kernel-wait wait build --watch test --wait 900    # 主壳空着时，这样接着等它

主壳没有被监视占住，等的期间照样可以交别的格子。反过来，一格在前台跑着时，这个 kernel 拒收别的格子（看一眼照样能看）：
跑得久、跑的时候还要往这个 kernel 交别的，就登记成监视；不然前台跑就行，或者把别的事交给另一台 kernel。

## 看一眼、翻历史、中断

.. code-block:: sh

   kernel-wait look build --source 'progress'        # 前台忙着也能看，不进历史
   kernel-wait kernel build history --first 3        # 这一生的历史：一行 JSON
   kernel-wait kernel build interrupt                # 停下前台这一格
   kernel-wait board snapshot                        # 现在有哪些 kernel、各自多忙
   kernel-wait presence heartbeat --name build       # 我还在，别收：点一下，在后台循环里半分钟一次
   kernel-wait attend build &                        # 我还在，别收：按住，断开就算走了；kernel 被回收时它以 1 退出（Agent 见下）

``kernel NAME …``、``daemon …``、``board …``、``presence …`` 是从对象的描述投影出来的命令：stdout 一行 JSON（``history``、``snapshot``
交的是原文：输出是一串分段，图是整段的 base64），复杂的参数写一段完整 JSON
（``daemon set-recycle-when --group undeclared --condition '{"idle_minutes": 60, "away_minutes": null, "running": "exclude"}'``）；单个字符串、数与可空的标量照常写（``--cwd /tmp``），规矩见各自的 ``--help``。
它们的退出码与下表同一套：被守卫拒绝或没有这个对象是 ``1``（原因在 stderr），用法错与守护者拒收的输入是 ``2``，被 SIGTERM 结束是 ``143``。

Agent 在 Bash 工具里按住，要让按住随自己的会话结束。实测 Claude Code 2.1.333：一次 Bash 调用里挂到后台的
``kernel-wait attend build &`` 活过这次调用，也活过会话结束，一直按着（``nohup setsid`` 也一样）；工具自带的后台运行则让
``claude -p`` 一直等它、不退出。Bash 工具每次调用起一个 ``bash -c``，它的 ``$PPID`` 就是宿主进程，把按住绑在它上面：

.. code-block:: sh

   ( kernel-wait attend build & a=$!; while kill -0 $PPID 2>/dev/null; do sleep 5; done; kill $a ) >/dev/null 2>&1 &

宿主退出以后至多 5 秒松开。中途要松开，结束那个 ``kernel-wait attend`` 进程。

## 退出码

.. list-table::
   :header-rows: 1
   :widths: 12 88

   * - 退出码
     - 含义（``cell``、``look``、``wait``）
   * - ``0``
     - 拿到了那一页，不论醒来的原因；格子里的错误是那一页的内容，不是命令的失败
   * - ``2``
     - 用法错：选项或格子头写错、同一个说法两处都写了；什么都不交
   * - ``1``
     - 没有这个 kernel、它此刻不能交（原因写在 stderr，例如哪一格正在执行）、连不上守护者，或在守护者没有交出地址的
       kernel 里没写 ``--url``
   * - ``130``
     - Ctrl+C：只是不等了

不想等了与停下这一格是两件事。按 ESC、Ctrl+C，或者工具自己的超时结束了命令，都只是走开：格子与监视照常跑，下一次
``wait`` 先看此刻，已经跑完的立即交回。要停下这一格，用 ``kernel NAME interrupt``。
