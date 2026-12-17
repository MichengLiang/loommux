# 048 取消已经请求、协程恰好已被唤醒时，监视照样以 ok 结束并送 📬

:发现: 2026-12-17，小汤（shellwork D-033 一批的审后修订，复现主刀审读照出的 ④）
:代码版本: ``f918e2b``
:性质: 转告
:来自: shellwork
:影响: 同一格里取消一个恰好已经等到结局的监视，下一页仍以 📬 送出那个结局；shellwork 前台已经写过的作业结局因此被再送一次
:涉及: ``src/loommux/in_kernel/watches.py:61-79、249-279``

## 现象与复现

``Watch.cancel()`` 的说明写着“请求一发出，它就算处理过，不再亮 ⏰，也不以 ``📬`` 送它的结局”。监视等的事恰好在取消之前完成时，
这句不成立。三格，不用 shellwork：

.. code-block:: python

   import asyncio
   复现事件 = asyncio.Event()
   async def 等事件():
       await 复现事件.wait()
       return "等到了：这一句不该以 📬 送出"
   watches.start("复现取消", 等事件(), remind=600);

.. code-block:: python

   复现事件.set()
   watches["复现取消"].cancel()

.. code-block:: python

   print(watches["复现取消"].status if "复现取消" in watches else "已退场")

第三格的那一页（2026-12-17，kernel 1/6）：

.. code-block:: text

   已退场 True
   <notice>
   📬 watch 复现取消 · 801 ms:
   '等到了：这一句不该以 📬 送出'
   </notice>

shellwork 撞上的是同一件事：同一格里 ``job.wait()`` 等到了作业结束，结局已经写在格子里，shellwork 随即取消跟随它的监视；
下一页仍以 📬 把结局再送一次（作业 ``%6`` 实测）。

## 原因

``in_kernel/watches.py:257-276``：``_run`` 只看 ``await watch._awaitable`` 怎样结束，正常返回就是 ``ok``，不看取消是否已经请求过
（读代码得出）。

为什么取消没有落地是推断，没有单独钻进 anyio 验证：两步在同一格里同步发生，``set()`` 已经唤醒了协程等的那个 future；
``cancel()`` 走 ``self._scope.cancel()``，anyio 的 asyncio 后端发现任务的等待已经完成，就把取消推迟到下一次回调。
格子结束、事件循环转起来时，协程先跑完它的下一步，不再经过任何 ``await``，于是正常返回。上面的复现与这个推断相符：
取消在 ``set()`` 之后请求，结局照送。

## 修复要守住的

* 取消请求在协程返回以前发出，监视就以 ``cancelled`` 结束：不送 📬，不 ``display`` 它交回的值，等它的人照常醒来。
  例如 ``with watch._scope`` 之后看 ``watch._scope.cancel_called``。
* 协程在取消请求以前已经结束的，照旧是 ``ok``，照旧送。
* 被取消的协程自己在 ``except CancelledError`` 里说的话照旧留着（shellwork 的跟随协程在那里说一句“只停了跟随”）。
* 上面三格的复现写成测试：第三格之后没有 📬。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/048-cancelled-watch-still-delivers.rst``）

``Watch.cancel()`` 在发 ``cancelling`` 旁路消息的同时记下 ``_cancel_requested``；``_run`` 在协程返回以后看它：请求过取消，结局就停在
``cancelled``，交回的值不记进 ``result``、不 ``display``，守护者按“被取消的不送”不送 📬。看的是这个同步记下的标记，不是
``scope.cancel_called``：从看一眼里取消时，``scope.cancel`` 经 ``call_soon_threadsafe`` 排进主循环才执行，``cancelling`` 却已经
当场告诉了守护者，看 ``cancel_called`` 时这条路上仍会漏。这一处写成 ``# constraint:``，已签收。

新增测试 ``tests/in_kernel/test_watches.py`` 的 ``test_a_watch_whose_wait_is_already_over_when_cancelled_still_ends_cancelled``：
记录里的三格，同一格里先 ``set()`` 再 ``cancel()``，断言 ``cancelled``、交回的值不在输出里；修复以前它是 ``ok``（红过）。
被取消的协程在 ``except CancelledError`` 里说的话不受影响：那条路上 ``await`` 不回来，结局本来就停在初值。

验收（新开的子 kernel 1/6/1，in_kernel 是新代码）：记录里的三格、shellwork 同一格显示已结束的 Job、同一格 ``job.wait()`` 等到失败
结局，三种情形后面的页上都没有 📬；没人等着、在后台自己结束的作业照常送到 📬。规格 ``Watch.cancel()`` 一条与 :ref:`约定与安灯：活过了等待的监视`
补上了这一句。
