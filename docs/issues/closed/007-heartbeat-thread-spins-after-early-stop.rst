# 007 拉起到一半就收时，jupyter_client 的心跳线程空转重建 socket，撞满 1023 个以 Too many open files 退出

:发现: 2026-12-01，分身，kernel-wait 测试体系第 8 项（复现单进程全量里的 zmq 线程异常）
:代码版本: ``1c39e35``
:性质: 缺陷
:影响: 拉起到一半就收的那一生，测试进程或守护者里多一条空转建 socket 的线程，最后以线程异常退出；测试里是一条偶发的警告
:涉及: ``src/kernel_wait/process.py:114-118``、``tests/test_reaping.py``

## 现象与复现

单进程全量带覆盖率时，``tests/test_reaping.py::test_a_life_stopped_while_starting_leaves_no_scope[12ms]`` 偶尔报一条线程异常
（``PytestUnhandledThreadExceptionWarning``）：jupyter_client 心跳线程在 ``channels.py:157`` 重建 socket 时
``zmq.error.ZMQError: Too many open files``。它只是警告，不让运行失败。2026-12-01 以 ``-W error::pytest.PytestUnhandledThreadExceptionWarning``
跑随机顺序的单进程全量（``--randomly-seed=1928011505 --cov=kernel_wait``）确定地复现；8 个 worker、两核压测、单独循环那一组 20 次都不出现。

探针（包住 ``HBChannel.__init__`` 与 ``_create_socket``）记下：出事的心跳线程就是这一条测试在 ``process.py:117`` 的
``start_channels()`` 里起的；出事时 context 没有关（``closed=False``），线程的 ``_running`` 是 True。每一档的 ``_spawn`` 约 12 ms，
``[12ms]`` 这一档的取消正落在 ``start_channels()`` 刚起心跳线程、``stop()`` 紧接着停通道的那一刻。

脱离 kernel-wait 的确定性复现（jupyter_client 8.10.0、pyzmq 27.3.0、libzmq 4.3.5）：

.. code-block:: python

   import threading, time, zmq
   from jupyter_client.channels import HBChannel
   slow_first, orig, calls = threading.Event(), HBChannel._create_socket, [0]
   def create(self):
       calls[0] += 1
       orig(self)
       if calls[0] == 1:
           slow_first.set(); time.sleep(0.2)   # 第一次建 socket 慢一点：stop() 一定落在这里
   HBChannel._create_socket = create
   errors = []
   threading.excepthook = lambda args: errors.append(repr(args.exc_value))
   hb = HBChannel(zmq.Context(), address="tcp://127.0.0.1:9")
   hb.start(); slow_first.wait(); hb.stop()
   print(calls[0], errors)

.. code-block:: text

   1024 ["ZMQError('Too many open files')"]

## 原因

jupyter_client ``channels.py`` 的 ``HBChannel``（8.10.0 与 2026-12-01 的 main 一致，实测）：

* ``_async_run`` 先 ``self._create_socket()``，再 ``self._running = True``；
* ``stop()`` 置 ``self._running = False``、``self._exit.set()`` 再 ``join()``。

``stop()`` 落在线程第一次建 socket 的途中时，线程随后把 ``_running`` 改回 True，进入循环；``_exit`` 已经置位，``_exit.wait(time_to_dead)``
立即返回，心跳收不到，于是立刻关掉旧 socket、建新的（``:157``），如此空转。关掉的 socket 带着 1 秒的 linger 留在 context 里，很快撞满
libzmq 每个 context 1023 个 socket 的上限，``zmq_socket`` 以 EMFILE 失败，线程带着异常退出，``join()`` 才返回。上游 issue 与 PR 里
按“HBChannel stop _running”“heartbeat Too many open files”搜不到同样的报告。

kernel-wait 用不着心跳：客户端由 manager 建，jupyter_client 的 ``is_alive`` 问的是 manager 的进程（``client.py`` 的 ``_async_is_alive``），
kernel 的死活由读者、一生的 cgroup 与守夜人看着；源码里没有一处读心跳。

## 修复要守住的

* 拉起到一半就收（拉起被取消、守护者退出），不留下空转的线程，也不报线程异常。
* 回归测试用确定的条件造出那个时序（让心跳线程第一次建 socket 变慢、取消落在通道刚起之后），不靠机器负载。
* 修好以后，线程里没接住的异常让测试失败（``error::pytest.PytestUnhandledThreadExceptionWarning``）。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/007-heartbeat-thread-spins-after-early-stop.rst``）

kernel-wait 不起心跳通道：``process.py`` 的 ``start`` 改成 ``start_channels(hb=False)``，旁边写明为什么（客户端由 manager 建，问死活问 manager
的进程，源码没有一处读心跳）。design.rst 约束表加一行；pytest 配置把线程里没接住的异常升为错误（``error::pytest.PytestUnhandledThreadExceptionWarning``），
testing.rst“守卫”那一条写成现状。

新增 ``tests/test_reaping.py::test_stopping_a_life_whose_channels_just_started_leaves_no_spinning_thread``：心跳线程第一次建 socket 慢 0.2 s、
就绪一步停住、测试一看到就取消，``stop()`` 必然落在那 0.2 s 里；断言不报线程异常、没有活着的 ``HBChannel`` 线程。拿掉修复时它以
``ZMQError: Too many open files`` 失败（反向验证）。原来复现的条件（单进程全量、``--randomly-seed=1928011505``、带覆盖率）322 条全过。

根在 jupyter_client 的 ``HBChannel``（``_async_run`` 先建 socket 后置 ``_running = True``）；上游没有同样的报告，报不报由主刀定。
