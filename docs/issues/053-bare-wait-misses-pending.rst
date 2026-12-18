# 053 不点名的 wait 在主壳空着时当场醒来，接不上上一格交出去、还在跑的作业与监视

:发现: 2026-12-18，小汤，与小亮查 shellwork 与 loommux 的等待联动、翻会话记录时
:代码版本: ``dc3e3e9``
:影响: 放到后台或活过了格子闹钟的作业与监视，不点名的 wait 一次调用白花，读的人还以为等过了
:涉及: ``src/loommux/observer/waiting.py:53-120``、``src/loommux/observer/conditions.py:55-95``、``src/loommux/observer/page.py:400-410``

## 现象与复现

上一格放到后台的作业，或格子闹钟先响时还在跑的监视，不点名的 ``wait`` 一个都不等：

.. code-block:: python

   复现 = shellwork.run("sleep 20; echo 完", background=60)

.. code-block:: text

   Out[24] · 23 ms:
   %2 在后台，约在 1m00s 以后

接着调 ``wait``（``timeout=30, silence=25``，不写 ``watches``），立即醒来，交回的是上一页原样，没有一个字提到 ``%2``。

Python 的监视也一样：格子闹钟 6 秒，登记一个 15 秒的监视，那一页写着 ``watch %4 · 6.0 s · 还在跑 · 等满 6 s``；接着不点名的
``wait`` 立即醒来，只交回一行 ``Out[26] · 21 ms``。

会话记录里（transcripts 的 ``tool_calls``，2026-12-13 至 12-18）：不点名的 ``wait`` 275 次，1 秒内醒来 101 次；其中 9 次的前一页上
明明写着在后台、待处理或 ⏰ 的作业。例如前一格写 ``%%loommux --wait 4``、``门禁二=shellwork.run("just check",cwd=lm,background=400)``，
接着 ``wait`` 写了 ``timeout=330, silence=300``，当场醒来。

“接着等”在两处指两件事：shellwork 的待处理行写 ``.wait(秒) 接着等``（在主壳里等），loommux 的页写 ``接着等用 wait``（工具）。
读到前一句去调工具的人，正好撞上这里。

## 原因

``wait`` 不给唤醒条件、不点名时等的是主壳此刻的这一格，主壳上没有格子就立即醒，画 kernel 此刻的样子（``docs/explanation/waiting.rst``
的“醒来那一页”；``src/loommux/observer/waiting.py:53`` 的 ``wait``）。上一格登记、交出去的监视不在它的条件里。读代码得出，
复现与之相符。

## 修复要守住的

* 读过一页、知道有东西还在跑的人，不点名接着等，等到的是那几样；醒来那一页说得出等了什么。
* 主壳上还有格子在跑时，不点名的 ``wait`` 照旧等那一格。
* 什么都没有可等时，照旧立即醒，说 kernel 此刻怎样。
* 服务不在“接着等”之列：它不会自己结束。
