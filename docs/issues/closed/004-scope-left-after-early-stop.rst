# 004 拉起到一半就收掉的 kernel，空 scope 一直挂在 systemd 里

:发现: 2026-11-30，小汤，做卫生时查三个“kernel-wait c”空 scope 的来历
:代码版本: ``6bbec7c``
:性质: 缺陷
:影响: 每次在 kernel 拉起期间回收它或关守护者，有一定机会在 systemd 用户实例里留下一个空 scope，越积越多，只能手动 stop
:涉及: ``src/kernel_wait/process.py:208-217``、``docs/explanation/design.rst:668-670``

## 现象与复现

kernel 还在拉起时就被收掉（守护者退出、回收、拉起被取消），它这一生的 scope 有时一直挂在 systemd 用户实例里：
``systemctl --user list-units --type=scope`` 列着 ``kernel-wait <名字>``，``active running``，里面一个进程都没有
（``cgroup.events`` 是 ``populated 0``，``TasksCurrent=0``），``--collect`` 不起作用，要手动 ``systemctl --user stop``。

2026-11-30 一天的测试门禁留下三个“kernel-wait c”；按其中一个测试单独重复跑（基线 0 个）：

.. code-block:: bash

   for i in 1 2 3 4 5 6; do
     uv run --package kernel-wait pytest -q -p no:randomly \
       "tests/test_kernels.py::test_a_kernel_creates_a_sibling_and_runs_a_cell_in_it"
     systemctl --user list-units --type=scope --all --no-legend | grep -c kernel-wait
   done

六次全部通过，留下两个空 scope（第 1、2 次各一个）。这个测试在格子里 ``Kernels.create("c", …)`` 以后不等它就绪，测试
结束、守护者关闭时 ``c`` 还在拉起。``tests/test_groups.py`` 里递归回收子树的测试（每个 kernel 都等到就绪）同样跑六次，
一个不留。

脱开 kernel-wait 也能复现，条件是在 systemd-run 与 systemd 握手的窗口里 SIGKILL 它，并且不立刻回收它（systemd 255.4，
WSL2）：

.. code-block:: python

   import signal, subprocess, time

   for ms in (0, 1, 3, 5, 10, 20, 50):
       for _ in range(6):
           p = subprocess.Popen(["systemd-run", "--user", "--scope", "--collect", "--quiet",
                                 "--description=probe-leak", "sleep", "10"])
           time.sleep(ms / 1000)
           p.send_signal(signal.SIGKILL)
           time.sleep(0.3)  # 僵尸留一会儿再收
           p.wait()

累计留下的空 scope：隔 0、1、3 ms 杀为 0；隔 5 ms 为 6；10 ms 为 12；20 ms 为 18；50 ms 不再增加（仍 18）。

同样的窗口里杀掉以后立刻回收（bash 的 ``kill -9`` 加 ``wait``），或在 scope 已经建好以后从外面、从里面写 ``cgroup.kill``
（包括带一个新会话子进程的情形），各 15–45 次，一个不留。

## 原因

实测：只有“握手窗口里被杀、杀后没有立刻回收”会留下空 scope。推断（没有读 systemd 源码核对）：systemd-run 已经把
自己的进程号交给 systemd、还没等到 scope 建好时被杀，成了僵尸；systemd 照样把这个进程号搬进新 scope 并报“Started”，
这个 cgroup 从没“有过进程”，``populated`` 不会从 1 变 0，systemd 等的“变空”通知永远不来。早于握手被杀，systemd
找不到进程号，不建 scope；晚于握手，systemd-run 已经 exec 成真正的程序，被杀时 cgroup 正常变空。

kernel-wait 正好在这个窗口里杀：``KernelProcess.stop()``（``src/kernel_wait/process.py``）在这一生还没记下时
用 ``_own_scope(self.pid)`` 找它，进程还在守护者的 cgroup 里时这一步抛 ``RuntimeError``，被吞掉；随后
``shutdown_kernel(now=True)`` 由 jupyter_client 对进程号发 SIGKILL，回收在之后才做。设计“一生一个 cgroup”说
“scope 随之由 systemd 收走”，这条路上不成立。

## 修复要守住的

* kernel 在拉起的任何时刻被收掉（守护者退出、回收、拉起被取消），之后 ``systemctl --user`` 里不留这一生的 scope。
  回归测试：拉起一个名字独特的 kernel，在 ``start()`` 开始后的若干毫秒（覆盖 0–50 ms）收掉，断言没有描述为
  ``kernel-wait <那个名字>`` 的 scope。
* 收掉这一生仍然是对它的 cgroup 写 ``cgroup.kill``：逃出进程组的进程一个不留。
* 绝不把守护者自己的 cgroup 当成这一生（``_own_scope`` 那一层守卫不变）。
* 正常拉起、重启、回收不多等：只有这一生还没记下时才有额外的一步，且有上界。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/004-scope-left-after-early-stop.rst``）

``KernelProcess.stop()`` 在这一生还没记下、进程还在时，不再当场找 scope、找不到就杀，而是等
systemd-run 把 kernel 搬进它的 scope（``process.py`` 的 ``_settled_scope``：每 2 毫秒看一次，到进了 scope、进程已退出，
或等满 ``SETTLE_SECONDS`` 为止），再照常停下进程、写 ``cgroup.kill``。看它退没退出用 ``waitid`` 带 ``WNOWAIT``，只看不收。
设计“一生一个 cgroup”补了一段并在约束表加一行，规格“kernel 进程”改写拉起到一半时的那一句。

新增 ``tests/test_reaping.py::test_a_life_stopped_while_starting_leaves_no_scope``：名字独特的 kernel，在 ``start()`` 开始后
0–60 毫秒按 4 毫秒一档取消，再像监督那样屏蔽取消地 ``stop()``，断言没有描述为 ``kernel-wait <名字>`` 的 scope。
旧的 ``stop()`` 上 16 档里 8 档失败（8–40 毫秒），修好以后连跑三轮 16/16 通过；
``test_a_kernel_creates_a_sibling_and_runs_a_cell_in_it`` 单独重复 6 次，不再留下 scope（修之前 6 次留 2 个）。
