# 040 寄到一格还没跑完的 kernel 的信，那一页没有人读时随那一格丢掉

:发现: 2026-12-14，小汤，审核寄信那几个提交时
:代码版本: ``fe315aa``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 缺陷
:影响: 寄信的人以为寄到了，收信的人从没见过它；两边都不会知道
:涉及: ``src/loommux/keeper/kernel.py:213``、``src/loommux/keeper/kernel.py:401-432``、``src/loommux/observer/page.py:204-217``
:相关: loommux#021 同一类：环境的话在没人读到时被下一格擦掉

## 现象与复现

有格子在跑时，``post`` 把信放进这一格的 ``notices``。闹钟先响、读的人走开以后信才到，格子随后跑完，而他没有再 ``wait`` 就交了下一格：
``submit`` 用信箱换掉 ``notices``，那封信没有画在任何一页上。寄信的一方早已得到“寄到了”。重启同样：``_ready`` 清空 ``notices``。

.. code-block:: python

   ticket = str(await eight.submit("long"))                              # tests/test_kernel.py 的 mailed()
   await runtime.submit(instance._accept, 1, CellRunning(ticket, 1))
   await person.post("先别提交")
   await runtime.submit(instance._accept, 1, CellFinished(ticket, "ok", None))
   await eight.submit("next")
   (await state(eight))["notices"]                                       # []

多常见：2026-12-03 到 14 日 ``.loommux/logs`` 里跑完的 28,863 格，闹钟先响过的 357 格，最后一页没有人读就交了下一格的 48 格、重启的 14 格、
回收的 12 格（按 ``cell.request``、``wait.request`` 的 ``outcome`` 是不是 ``reached`` 数）。信还要恰好在闹钟响过以后到，所以更少；
到写下这份记录时，日常的守护者还没有 ``post``，没有真的丢过。

## 原因

环境的话归它说出时正在跑的那一格，那一格过去就过去了。这对体征一类工具是对的：它说的是那一格。信说的不是那一格，只是恰好落在上面，
却照同一条规矩走。监视的结局以前也这样丢过，后来由画页面的一方报“画了哪些”（``Kernel.delivered``），没送到的归下一格。

## 修复要守住的

* 信没有画在任何一页上，就归下一格；画过的不再送一次。闹钟先响的那一页画了它，也算送到。
* 重启时同样：没送到的交给新一生的第一格。
* 体征这样的环境的话不跟着带：它们说的就是那一格。
* 带过去的信仍算在寄信的人的上界里。

想过、不行的一条路：格子在跑时也一律放进信箱，等下一格。那样一轮里的最后一格跑完时，信不在那一页上，读的人说完话停下，信就一直等着；
忙着时收到信、当场回一句的那条路（``docs/how-to/letters.rst``）就断了。

## 要小亮定的

现在改，还是等真的丢过一封再改。照 ``delivered`` 的样子补，要改 kernel 对象、画页面的一方与规格三处。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/040-letter-on-an-unread-page.rst``）

下一格的那一页先说一声是哪一格没看过，再接上它那里没有人读到的话：设计见 docs/explanation/waiting.rst 的“没看过就过去了的一格”，形状是小亮定的，连没看过的输出一起提。欠不欠只在人走的那一刻记（``Kernel.left``），画了跑完的样子就划掉（``Kernel.delivered`` 的 ``cell``）。新增测试在 tests/test_kernel.py、tests/test_waiting.py 与 tests/test_notices.py。

记录里的 48 格数错了 4 格：那 4 格在等监视，闹钟响时回来的那一页已经画着跑完的样子，实际是 44 格。逐格对过会话记录：29 格是自己中断的，8 格随后把输出读了回来，4 格是小亮按了停，没有发现一次因为没读而误了事。
