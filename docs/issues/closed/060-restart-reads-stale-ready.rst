# 060 读者坏过的那一台重启时，读到上一生剩下的 kernel_info 回答，误以为已经就绪

:发现: 2026-12-22，小汤，发 0.13.0 前跑门禁时
:代码版本: ``a9483b8``
:性质: 缺陷
:影响: 守护者读消息出错、结束了一台的一生以后，restart 偶尔停在 restarting，约 30 秒后失败；再 restart 一次多半就好
:涉及: ``src/loommux/keeper/process.py:234-274``、``tests/keeper/test_isolation.py:39-68``

## 现象与复现

发 0.13.0 前的 ``just check`` 红过一条：``tests/keeper/test_isolation.py::test_a_reader_that_breaks_ends_only_its_own_life``，``restart`` 以后
30 秒还是 ``restarting``。kernel 的标准错误里是 ipykernel 7.4.0 的断言：

.. code-block:: text

   File ".../ipykernel/kernelbase.py", line 1287, in create_subshell_request
     control_socket = self.shell_channel_thread.manager.control_to_shell_channel.from_socket
   File ".../ipykernel/shellchannel.py", line 43, in manager
     assert current_thread() == self.parent_thread

照原样重跑 24 次（单跑 12 次、8 个 worker 12 次）都绿。把两个条件造出来就稳定地红：让坏掉的读者在抛出之前多发一次 ``client.kernel_info()``、等 1 秒
（回答留在 shell 通道里没有人读）；再用 ``PYTHONPATH`` 上的 ``sitecustomize.py`` 让主线程第一次取 ``ShellChannelThread.manager`` 时先睡 0.3 秒。
各跑 3 次：

.. code-block:: text

   没有旧回答，不撑宽   3 绿   从 _spawn 完到 _open_subshell：0.53–0.57 s
   没有旧回答，撑宽     3 绿   0.79–0.85 s
   有旧回答，不撑宽     3 绿   0.20、0.20、0.51 s
   有旧回答，撑宽       3 红   0.20 s

## 原因

实测：有旧回答时，新的一生还没起好，``wait_for_ready`` 就回来了（0.20 s，正好是它清 iopub 时等的那 0.2 秒）。

读代码：

* ``jupyter_client`` 的 ``wait_for_ready`` 每一轮都再发一次 ``kernel_info``，1 秒没等到、或 iopub 上 0.2 秒没有消息就再来一轮，所以起得慢的一生会有
  多出来的回答。平时读者开始读以后把它们读走；读者坏了，shell 与 iopub 上的都留着。它认回答只看 ``msg_type``，不看父消息号。
* ``KernelProcess.restart`` 沿用同一个客户端，通道里剩下的跟着到了下一生。
* 子壳申请于是早早排在 control 通道里。ipykernel 的 ``Kernel.start`` 先给 control 接上处理函数（在 control 线程里跑），下一步才由主线程第一次取
  ``manager``；control 线程抢先，就是上面的断言，而且没有回答，守护者等满 ``READY_SECONDS``。

推断：门禁那一次是机器忙（那时内存与 IO 压力都高），第一生起得慢，留下了多出来的回答。那一次的通道里有什么没有记录。

碰上的条件：读者坏过一次，那一生又起得慢，再 ``restart``。0.12.1 里也是这样，与 0.13.0 同步的副本无关。

## 修复要守住的

* 重启以后算就绪，凭的是新的一生自己的回答；上一生在 shell 与 iopub 上剩下的，不论几条，都不算。
* 读者没坏的重启照旧：不多等，交格子、子壳与版本都照常。
* 上面“有旧回答，撑宽”那一格写成测试，修好以前红、修好以后绿。

可以走的方向，没有验过：``restart`` 收掉旧进程以后换一个新的客户端，旧通道连同剩下的一起关掉。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/060-restart-reads-stale-ready.rst``）

客户端与这一生同寿命：``KernelProcess._end_life`` 关掉它，``restart`` 收掉旧的一生以后走与 ``start`` 相同的一段，另建一个。上一生在 shell 与 iopub 上
剩下的，不论几条，随旧通道一起没了。没有去旧通道里一条条清：清完到新进程起来之间还会不会再到，要另证。

新增测试 ``tests/keeper/test_isolation.py::test_what_the_old_life_left_unread_does_not_make_the_new_one_ready``：坏掉的读者抛出之前多问一次
``kernel_info``、等回答到了不读走，再用一个开机文件把 ipykernel 的那一刻撑到 0.3 秒。修以前红在同一条断言上，修好以后绿。
