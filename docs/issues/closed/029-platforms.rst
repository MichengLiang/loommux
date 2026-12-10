# 029 只在 Linux 上跑：要 macOS 的译本与 Windows 的位置，平台差异集中在一处

:发现: 2026-12-10，小汤，与小亮调查跨平台时，在本机 Windows 11 上实测
:代码版本: ``be0e831``
:性质: 愿望
:影响: Linux 以外起不了 kernel（kernel 的 argv 以 systemd-run 开头，等退出用 pidfd，读 /proc 与 cgroup）；照现在的写法补别的平台，差异会散进九个文件
:涉及: ``src/loommux/keeper/process.py:37、153、182、295、371``、``src/loommux/in_kernel/lifeline.py:38、86``、``src/loommux/keeper/readings.py:69``、``src/loommux/keeper/kernel.py:316``、``src/loommux/keeper/supervision.py:345``、``src/loommux/serving.py:158``、``src/loommux/in_kernel/environment.py:24``、``src/loommux/in_kernel/wakeup.py:41``、``src/loommux/in_kernel/logs.py:68``、``src/loommux/in_kernel/history.py:172``
:相关: loommux#019 的“Windows”一节：其中“中断只打前台没有等价的”被这里的实测推翻

## 现在的样子

设计总纲的“边界”写着：只在 Linux（WSL2）上跑过，kernel 经 ``systemd-run --user --scope`` 启动，进程退出的发现依赖 pidfd。
Linux 专属的写法散在九个文件里（读码）：

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - 位置
     - 用到的 Linux 语义
   * - ``src/loommux/keeper/process.py:37``、``:153``、``:182``、``:295``、``:371``
     - ``systemd-run`` 开 scope；读 ``/proc/<pid>/cwd``；``pass_fds`` 交日志管道；``os.pidfd_open`` 等退出；写 ``cgroup.kill``
   * - ``src/loommux/in_kernel/lifeline.py:38``、``:86``
     - 守夜人：把 ``JPY_PARENT_PID`` 当进程号，pidfd 等守护者，``cgroup.kill``；关掉 ipykernel 的父进程轮询器
   * - ``src/loommux/keeper/readings.py:69``
     - 看板读 cgroup 的 ``memory.current``、``memory.stat``、``cpu.stat``
   * - ``src/loommux/keeper/kernel.py:316``、``src/loommux/keeper/supervision.py:345``
     - ``os.kill`` 发 ``SIGINT``、``SIGKILL``
   * - ``src/loommux/serving.py:158``
     - ``SIGUSR1`` 打所有线程的栈
   * - ``src/loommux/in_kernel/environment.py:24``
     - 读 ``/proc/self/environ`` 取 exec 时的环境
   * - ``src/loommux/in_kernel/wakeup.py:41``
     - 事件循环的 ``add_reader`` 挂唤醒套接字
   * - ``src/loommux/in_kernel/logs.py:68``
     - 对管道的写端 ``select``
   * - ``src/loommux/in_kernel/history.py:172``
     - ``os.register_at_fork``

Linux 以外，kernel 的 argv 第一项 ``systemd-run`` 就不存在（推断，没有在 macOS 上跑过）。

## 小亮定下的（2026-12-10）

* loommux 主要服务 Linux，设计一律按 Linux 的形状。Linux 是原文，别的平台是译本：平台差异集中在一个子包里，全项目只有一处问
  ``sys.platform``。
* Linux 原文里不出现“没有……时”。Linux 上没有 systemd 用户实例照旧起不来（说出 systemd-run 的原话），不退到进程组。
* macOS 这次做完整；Windows 留好位置，不完整实现。
* CI 用 GitHub 托管的 macOS 机器（仓库公开）。

## 方向：按平台集中，不按能力探测

考虑过、否掉的一条路：按能力探测，例如“没有 ``/proc/self/cgroup`` 就不起守夜人”“唤醒描述符已经有人登记就跳过”“没有 fork 就不挂钩子”。
这些判断在 Linux 上永远不成立，却要写进 Linux 的原文，读的人会去想“什么时候会没有”；变化的根源只有一个事实（是哪个平台），拆成 N 个
能力探测，等于把一份知识抄成 N 份，还造出“有 ``/proc`` 却没有 pidfd”这种不会出现的组合。前例：OpenSSH 只为 OpenBSD 写，可移植版另有
``openbsd-compat/``；CPython 的 ``os.path`` 在 ``os.py`` 里选一次 ``posixpath`` 或 ``ntpath``；``asyncio`` 在包根选一次
``unix_events`` 或 ``windows_events``；psutil 选一次 ``_pslinux``、``_psosx``、``_pswindows``。

Jupyter 自己的跨平台抽象（读码，jupyter_client 8.10、ipykernel 7.4）：

* kernel provisioner（``jupyter_client/provisioning/provisioner_base.py``）管拉起、发信号、杀掉、等待、清理，工厂经 entry point 组
  ``jupyter_client.kernel_provisioners`` 按 kernelspec 的 ``metadata.kernel_provisioner.provisioner_name`` 找。
* ``LocalProvisioner.send_signal`` 在 Windows 上把 SIGINT 换成中断事件（``jupyter_client/win_interrupt.py``）；在 POSIX 上偏好
  ``killpg``，与“中断只打前台”相冲，所以 POSIX 上仍由 loommux 只给 kernel 进程发 SIGINT。
* ``launcher.py`` 在 POSIX 上 ``start_new_session=True``、``JPY_PARENT_PID`` 是进程号；在 Windows 上 ``JPY_PARENT_PID`` 是父进程的
  句柄，另有 ``JPY_INTERRUPT_EVENT``，``close_fds=False``。
* ipykernel 的 ``interrupt_request`` 在 Windows 上不支持（``kernelbase.py`` 的 ``_send_interrupt_children``）；
  ``ParentPollerWindows`` 用 ``WaitForMultipleObjects`` 同时等中断事件与父进程句柄。
* psutil 7.2 的 ``Process.wait`` 在 Linux 用 pidfd、macOS 用 kqueue 的 ``NOTE_EXIT``、Windows 用 ``WaitForSingleObject``，可等完会
  ``waitpid`` 收掉子进程，抢 jupyter_client 手里 ``Popen`` 的退出码，只能借它的思路：POSIX 上“等一个描述符变得可读”，只看不收。

## Windows 实测（2026-12-10）

本机 Windows 11 专业版 26200；从 WSL 经 ``pwsh.exe`` 调 Windows 的 uv：
``uv run --no-project --python 3.13 --with ipykernel --with jupyter_client --with pyzmq --with psutil --with pywin32 python <探针>``，
得到 CPython 3.13.3、pyzmq 27.3.0（libzmq 4.3.5）、ipykernel 7.4.0、jupyter_client 8.10.0。探针用 ``AsyncKernelManager(kernel_name="python3")``
起 kernel、交格子、``interrupt_kernel()``，并用 pywin32 的 ``win32job`` 管作业对象。

通信：``zmq.has("ipc")`` 为假；``transport="ipc"`` 起 kernel 报 ``ZMQError('Protocol not supported …')``。TCP 能用，kernel 警告
“running over TCP without encryption”；jupyter_client 8.10 的 CurveZMQ 传输加密是对应的办法。

中断（``KernelManager.interrupt_kernel``，走中断事件，只落到 kernel 进程）：

.. list-table::
   :header-rows: 1
   :widths: 46 24 30

   * - 前台在做什么
     - 中断以后多久停
     - 结局
   * - ``while True: pass``
     - 0.15 秒
     - ``KeyboardInterrupt``
   * - ``await asyncio.sleep(12)``
     - 0.69 秒
     - ``CancelledError``
   * - ``time.sleep(12)``
     - 11.02 秒（睡完才停）
     - ``KeyboardInterrupt``
   * - ``subprocess.run`` 等一个睡 10 秒的子进程
     - 9.96 秒（子进程结束才停）
     - ``KeyboardInterrupt``

所以 loommux#019 的“Windows”一节说“中断只打前台”没有等价的，不成立；老实现（归档 ``projects/loommux-archive/src/loommux/session.py:283``）
在 Windows 上换掉整台 kernel，理由“ipykernel cannot receive Ctrl+C there”也不成立。停不下的只有主线程睡在阻塞的 C 调用里：
``ParentPollerWindows`` 用 ``_thread.interrupt_main()``，它不置 CPython 在 Windows 上唤醒阻塞调用用的 SIGINT 事件。在 kernel 里从另一条
线程 ``signal.raise_signal(signal.SIGINT)``，1.0 秒就唤醒了 ``time.sleep(12)``：这是可以寄给 ipykernel 的改进。

作业对象（``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``）：

* 起完 kernel 再装作业（老实现 ``projects/loommux-archive/src/loommux/kernel/runtime.py`` 的 ``attach``）：作业里只有一个进程，就是
  kernel 里 ``os.getppid()`` 的那一个。venv 的 ``Scripts\python.exe`` 是启动器，再派生真解释器；jupyter_client 记下的进程号是启动器的。
  关掉作业以后，kernel 起的 ``sleep(600)`` 子进程都还活着（``Get-CimInstance Win32_Process`` 看到四个，启动器各派生一个）。
* 挂起拉起再装：jupyter_client 把 ``creationflags`` 原样交给 ``Popen``。

  .. code-block:: python

     await km.start_kernel(cwd=root, creationflags=0x00000004)   # CREATE_SUSPENDED
     handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, km.provisioner.pid)
     win32job.AssignProcessToJobObject(job, handle)
     psutil.Process(km.provisioner.pid).resume()

  挂起时状态是 ``stopped``、还没有子进程。恢复以后作业里有启动器、真解释器（父进程是启动器）与全部后代：一个子进程与它的孙进程、
  ``DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`` 起的、``CREATE_BREAKAWAY_FROM_JOB`` 起的（``CreateProcess`` 成功了，进程仍在作业里）、
  以及 conhost，共 11 个。作业的记账读得到（CPU 0.531 秒、活跃 11 个），psutil 汇总私有内存 88.8 MiB。关掉作业句柄以后一个不剩。
* 从 WSL interop 拉起的进程本来就在一个作业里（``IsProcessInJob`` 为真），嵌套照样成功。老问题簿的 001（归档
  ``projects/loommux-archive/docs/issues/001-windows-nested-job-object.rst``）怀疑外层作业不许嵌套；这里看到的缺口是起完再装。

其余：

* kernel 里 ``nt.environ`` 是 exec 时的快照：ipykernel 后设的 ``TERM`` 在 ``os.environ`` 里是 ``xterm-color``，``nt.environ`` 里没有；
  拉起时交的变量两边都在。
* kernel 的事件循环是 ``ProactorEventLoop``（策略 ``WindowsProactorEventLoopPolicy``），已经有 asyncio 设的唤醒套接字，
  ``add_reader`` 抛 ``NotImplementedError``：``in_kernel/wakeup.py`` 要修的那件事（ipykernel#881）在 Windows 上不存在，它照现在的写法会报错。
* ``app.parent_handle`` 是句柄（732），``app.interrupt`` 是中断事件（728），轮询器是 ``ParentPollerWindows``：它同时管中断，不能像
  Linux 上那样关掉。
* ``close_fds=False``：探针自己的标准输出管道被 kernel 留下的孤儿攥着，调用探针的一方等了 5 分多钟等不到结尾。``pass_fds`` 不支持，
  日志管道要换成可继承的句柄，并且拉起时互斥。
* 没有 ``os.register_at_fork``、``os.pidfd_open``、``signal.SIGKILL``、``signal.SIGUSR1``。
* psutil 读得到 kernel 的工作目录；要读真解释器的，不是启动器的（推断，由上面的启动器得出）。
* anyio 4.16 的 ``open_signal_receiver(SIGINT, SIGTERM)`` 在 Windows 的 asyncio 后端上抛 ``NotImplementedError``（实测）；Hypermorph 的
  ``RuntimeServer``（``playground/Hypermorph/src/hypermorph/http/server.py:457``）把它收进 errors 以后立即请求停止，``loommux serve``
  在 Windows 上起来就停（读码）。

## macOS（推断，没有 Mac）

* 边界是进程组：jupyter_client 拉起时已经开新会话，进程组号就是 kernel 的进程号；回收靠它现成的 ``killpg``。逃出进程组的不承诺。
* 等退出：kqueue 登记 ``KQ_FILTER_PROC`` 与 ``KQ_NOTE_EXIT``，kqueue 描述符本身可轮询，交给 ``anyio.wait_readable``，只看不收
  （psutil 的 ``_psposix.py`` 里 ``wait_pid_kqueue`` 是现成的写法）。
* 工作目录与看板读数用 psutil；看板读进程组里的全部进程，与回收同一个边界。
* exec 时的环境：``posix.environ`` 与 ``os.environ`` 是同一个字典（Linux 上实测 ``os.environ._data is posix.environ``），会被 ipykernel
  改写；取 ``sysctl`` 的 ``KERN_PROCARGS2``（psutil 也这样读）。
* 没有守夜人：孤儿过继给 1 号进程 launchd，没有 subreaper，ipykernel 的 ``ParentPollerUnix`` 让 kernel 自己退出（ipykernel#1605 的竞态
  在这里不成立）；进程组里其余进程与守护者的临时目录不承诺。
* 中断、唤醒、fork 钩子、``pass_fds``、ipc、``SIGUSR1`` 与 Linux 相同。Unix 套接字路径上限 104 字节，估算约 87。

## 第二道闸：没有 Mac 也看得见译本跟没跟上（实测，basedpyright 1.40.2）

模块可以当 Protocol 的实现。选择处这样写，basedpyright 以 ``--pythonplatform Darwin`` 检查时，macOS 那份漏了接口里的一项，当场报
``Module("…macos.kernel") is not assignable to declared type "Kernelside"``、``"at_fork" is not present``：

.. code-block:: python

   if sys.platform == "win32":
       from pkg.platforms.windows import kernel as native
   elif sys.platform == "darwin":
       from pkg.platforms.macos import kernel as native
   else:
       from pkg.platforms.linux import kernel as native

   here: Kernelside = native

* 写成 ``match sys.platform`` 时三个分支都被分析，类型是三个模块的并集，误报；``if``/``elif`` 才被当成静态条件。
* 按 Linux 检查的那一遍，Linux 代码误用了别的平台才有的接口（``nt.environ``）也报出来。
* ``pyproject.toml`` 的 ``executionEnvironments`` 按目录换 ``pythonPlatform``，对 typeshed 里按平台写的条件不起作用；要用命令行的
  ``--pythonplatform`` 分开跑。

## 修复要守住的

* Linux 原文（守护者与 kernel 里的代码，以及 Linux 的那份实现）里没有平台判断与“没有……时”；全项目只有一处问 ``sys.platform``。
* Linux 上行为与测试不变：现有测试照旧全绿，不加 ``skipif``。
* macOS：拉起、交格子、中断只打前台、重启、回收以后进程组里不剩、守护者退出时 kernel 自己退出、看板有读数、工作目录读得到。
* Windows：选择处有它，那份实现符合接口；守护者启动时说清 Windows 还没有，不在半路以 ``AttributeError`` 之类失败。
* 门禁里 basedpyright 按 Linux、Darwin、Windows 各跑一遍：哪份实现漏了接口里的一项，Linux 上的门禁就不过。
* 各平台的偏差与不承诺只写在一处设计文档里，规格与别的篇照旧只写 Linux。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/029-platforms.rst``）

平台差异按平台集中，逐包的提交：

* ``365a305``：守护者一侧碰操作系统的代码收进 ``platforms/keeper.py`` 与 ``platforms/linux/keeper.py``（Linux 原文），设计写进
  :doc:`/explanation/platforms`；停下与重启改为先收边界、再请 jupyter_client 收它拉起的那一个进程。
* ``234b02d``：kernel 一侧收进 ``platforms/in_kernel.py`` 与 ``platforms/linux/in_kernel.py``，守夜人脚本成 ``platforms/linux/warden.py``。
  全项目问 ``sys.platform`` 的只剩这两个选择处。
* ``cda2e9f``、``e5c6699``：macOS 的译本（``platforms/macos/``）：进程组加进程树的边界、kqueue 等退出、``KERN_PROCARGS2`` 取拉起时的环境、
  同一个 kqueue 守着守护者与 kernel 的守夜人；macOS 自己的测试在 ``tests/platforms/macos``。
* ``e68db33``：Windows 留好的口（``platforms/windows/``）。与上面“修复要守住的”字面不同的一处：守护者照常起来，拉起 kernel 时说“loommux 还
  没有 Windows 的译本”，kernel 对象以这句话结束（设计时定下，:doc:`/explanation/platforms` 的“Windows：留好的口”）。
* 类型检查按 Linux（门禁的车道，``pythonPlatform = "Linux"``）、Darwin、Windows（``tests/test_platforms.py``）各跑一遍。
* ``a7d92e2``、``b04e5ec`` 与这一个提交：CI 在 GitHub 托管的 macOS 26 arm64 机器上从仓库建页面与分发物、装进全新的环境，跑 macOS 那一套
  18 条；其中 ``test_life.py`` 逐项走过上面 macOS 那一条：拉起、交格子、中断只打前台、重启、回收以后进程组与进程树里不剩、守护者停下与
  被杀时这一生随之收掉、看板有读数、工作目录读得到。run 48554801690 全绿（2026-12-10，CPython 3.13.17）。
* 在 macOS 上实测得到的：kqueue 的 dup 描述符等得到退出；venv 的 ``bin/python`` 是启动器，带着 ``__PYVENV_LAUNCHER__`` 与
  ``__CF_USER_TEXT_ENCODING`` exec 真解释器；同用户进程的 uss 读得到（看板仍取 rss）。

Linux 上的行为与测试不变，没有加 ``skipif``。Windows 的两件上游事（ipykernel 的 ``ParentPollerWindows`` 改用 ``signal.raise_signal``、
Hypermorph 的 ``serve_signals`` 在 Windows 上起来就停）等写 Windows 的译本时再办。
