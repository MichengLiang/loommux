# 072 回收两遍都收不掉的 kernel，留下没关的 zmq 连接；它成了垃圾以后，回收能把整个线程堵死

:发现: 2026-12-25，小汤，勘察 loommux 的测试用时，见一条测试 61 秒还报通过
:代码版本: ``2ddd0fa``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 缺陷
:影响: 维护者：门禁时红时绿，红在不相干的测试上，或者一条测试卡 60 秒还报通过；使用者：守护者每碰上一次收不掉的 kernel，就漏掉它的一组 zmq 连接
:涉及: ``src/loommux/keeper/supervision.py:292-303``、``src/loommux/keeper/process.py:304-324``
:相关: loommux#068 测试里红过的那一次，多半是这个根

## 现象与复现

门禁时红时绿，红在与它不相干的测试上，有两种样子，都在 ``tests/keeper/test_isolation.py`` 前后：

* 2026-12-25 全量跑，``test_a_kernel_that_gets_no_directory_fails_to_start_and_takes_nobody_along`` 用了 61.34 s，照样 ``PASSED``（单跑 1.3 s）。警告里有
  ``Exception ignored in: <function Context.__del__>``，栈停在 ``Context.term``，里面是 pytest-timeout 的 ``Failed: Timeout (>60.0s)``：时限到了来打断，抛出的异常落在
  ``__del__`` 里，被 Python 吞掉，测试接着跑完。
* 2026-12-25 ``just check``，``test_a_message_the_reader_cannot_translate_is_skipped`` 红：第一台 kernel 停在 ``starting``，``pid`` 与 ``error`` 都空，“等满 30 秒”。同一条测试的警告里
  是同样两个没关的 Context（1 个与 4 个 socket）。事件循环整个堵着，里面 30 秒的时限没有机会到点；外面 60 秒的来打断以后，它一看表已经过了。loommux#068 写的那一次
  也是这个样子，也红在这个文件里。

丢下它们的是 ``test_a_recycling_that_breaks_takes_nobody_along[every time]``：每条测试收尾以后在 ``gc.get_objects()`` 里数没关的 ``zmq.Context``，这一条以后多出 2 个，
同一文件别的都是 0。

不经测试，起一台真 kernel，杀掉它，``KernelProcess`` 不 ``stop``，每次都堵：

.. code-block:: python

   gc.disable()
   anyio.run(起一台并杀掉, 留着)      # 事件循环在这里关掉
   丢下的 = 留着.pop()
   丢下的.me = 丢下的                 # 成环，只有垃圾回收收得掉
   del 丢下的
   gc.collect()

.. code-block:: text

   ResourceWarning: Unclosed context <zmq.asyncio.Context(4 sockets) at 0x78bc99902330>
   destroy： <zmq.asyncio.Context(4 sockets) at 0x78bc99902330> 数得出的 socket 0
   Timeout (0:00:04)!
     File ".../zmq/sugar/context.py", line 264 in term
     File ".../zmq/sugar/context.py", line 322 in destroy
     File ".../zmq/sugar/context.py", line 140 in __del__

## 原因

以下都是实测（CPython 3.13.18、jupyter_client 与 pyzmq 是共享环境里的）：

* ``_Tending.sweep`` 收第二遍还出错时，只杀 kernel 那一个进程。平时关连接的两处都在 ``KernelProcess.stop`` 里、收边界的后面：客户端的在 ``_end_life``，manager 的在
  ``shutdown_kernel`` 末尾。收边界抛了错，两处都走不到。
* 垃圾回收先清空指向垃圾的弱引用，再调 ``__del__``。``Context.destroy`` 靠弱引用集合 ``_sockets`` 找自己的 socket，此刻数到 0 个，一个也没关就去 ``term()``；``term`` 等的是
  socket 都关掉，而关它们的 ``Socket.__del__`` 排在后面，永远轮不到。
* 要连同 socket 一起成为垃圾才堵。事件循环活着时，它的选择器拿着其中三个 socket，``KernelProcess`` 没了，Context 照样有人拿着：不堵，一直漏着。所以日常的守护者里是漏，不是卡死；
  卡住的是测试进程（每条测试关一次循环，``caplog`` 留着的回溯又拿着 ``KernelProcess`` 过了那一刻）与同样会关循环的宿主。
* 发给已经不在的进程、没有送出的消息与此无关：有没有都一样堵。

## 修复要守住的

* 看护结束以后，不论从哪条路结束，这一台的 zmq 连接都关了；关它不会等很久。
* 收不掉时照旧只杀 kernel 那一个进程，不主动收尸（loommux#065）。
* 兄弟照常，守护者不退出。
* ``__del__`` 里抛出的异常从此让测试失败：超时被它吞掉过，绿的就不可信。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/072-connections-left-after-failed-recycle.rst``）

收不掉时，``_Tending.sweep`` 杀掉 kernel 那一个进程以后，再叫 ``KernelProcess.let_go``：关掉客户端的几条通道与它的 Context，再用 jupyter_client 公开的 ``cleanup_resources``
关掉 manager 的那一份（``destroy(linger=100)``，至多等 100 毫秒）。两处都不碰进程，也不收尸。

``tests/keeper/test_isolation.py`` 添 ``test_a_kernel_that_cannot_be_taken_down_leaves_no_connection_open``：守护者退出以后，当场数进程里多出来的、没关的 ``zmq.Context``，应当一个
没有；改之前它红，列出的正是那两个。判据是“有没有没关的”，不是“堵不堵”：堵不堵要看垃圾回收落在哪一刻。

``pyproject.toml`` 的 ``filterwarnings`` 把 ``PytestUnraisableExceptionWarning`` 升为错误：抛在 ``__del__`` 里的异常从此让测试失败（拿一条在 ``__del__`` 里抛异常的测试试过，升级以后
红，不升级就绿）。设计补在 ``docs/explanation/keeper.rst`` 的“一台出错，只淹这一台”与 ``docs/explanation/testing.rst`` 的“守卫”。

升级以后全量跑过，每条测试收尾时各数了一遍没关的 Context：别的测试一个都没有留下。

审的时候照出一处，随后的一个提交补上：``let_go`` 自己出错时会冲出舱壁，带倒守护者。顺着查，关客户端出错还会留下两样：旧连接以同一个身份连着同一组套接字，新一生的回答可能
送到它那里，等不到就绪；``_reaped`` 还是真的，新一生回收时不收边界，它派生的进程漏掉。现在 ``_disconnect`` 先放下再关、出错也关掉 Context，``_end_life`` 把它排在最后，
``let_go`` 一份出错另一份照样关，出的错只写 ``crash``。
