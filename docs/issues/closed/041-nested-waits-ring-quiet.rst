# 041 在一格里等别的 kernel 或命令，里面一直在动，外面的静默闹钟照响

:发现: 2026-12-14，小亮与小汤，商量 shellwork 的输出要不要收起来时
:代码版本: ``9a3064a``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 缺陷
:影响: 在格子里等别的 kernel、安静地等命令的人：事情好好地在跑，十秒就被叫回来一趟；shellwork 没法把输出收起来
:涉及: ``src/loommux/contract/translator.py``、``src/loommux/contract/sideband.py``、``src/loommux/keeper/kernel.py``、``src/loommux/observer/conditions.py``

## 现象与复现

外面一格用 ``loommux.cell`` 等另一台 kernel，里面那一格每秒打一行，外面没写 ``--silence``：第 10 秒以静默醒来，那一页是空的，再等一次
才看到结果（2026-12-14，日常的守护者上实测）。

.. code-block:: python

   外 = await Kernels.create("外层", parent=Kernels.id); await loommux.wait(外)
   里 = await Kernels.create("里层", parent=Kernels.id); await loommux.wait(里)
   r = await loommux.cell(外, f'''%%loommux --wait 25
   import loommux
   里 = await Kernels.get("{里.descriptor.object_id}")
   r = await loommux.cell(里, "import time\\nfor i in range(14): print(i, flush=True); time.sleep(1)", timeout=20)''')
   r.reason                                  # 'quiet'，应当是 'reached'

``shellwork.run(…, echo=False)`` 同样：任务每秒打一行、跑 14 秒，外面第 10 秒回来。平常的 ``run()`` 不这样，只因为它把任务的输出边跑边抄到
页面上，顺带拨回了闹钟。shellwork 想把输出收起来，先要有这一条，否则每个超过十秒的命令都会误响。

## 原因

静默看的是这一格的槽位与输出（``cell_part``）。等着的那件事在动，这个事实只有 kernel 里等它的那段代码知道，没有路说给守护者。

实测过的一半：在格子里每秒发一条展示消息，MIME 是守护者不认得的 ``application/vnd.workbench.activity``、不带 ``text/plain``，翻译器把它丢掉，
页面上什么都没有，闹钟也没有拨回。没有试过的另一半（推断）：翻译器认得它、在槽位上记下最近一次动静，``cell_part`` 读的就是槽位，
观察者那一侧不用改。

## 修复要守住的

* 里面有动静，等着它的那一格的静默重新计时；里面停住不动，到点照样响。
* 不往页面、历史与 ``Outputs`` 里添一个字。
* 套几层都成立：里面的命令吐字，等着那一格的外面一格也算动了。
* 登记成监视的等待，算监视自己的动静，不算前台那一格的。
* 一秒吐几千行的命令，不让守护者跟着提交几千个版本。
* 说话的一方不必导入 loommux：shellwork 在没有 loommux 的地方照常用，照环境的话那样约定一种消息。

道理在 docs/explanation/design.rst 的“一层套一层”，定时报平安与跟着里面的 ``wait`` 走为什么不取，也在那一篇。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/041-nested-waits-ring-quiet.rst``）

等着的那一方看见那件事动了，在自己的父消息头下发一条 ``application/vnd.workbench.activity``，守护者把时刻记在那一格、那一眼或那个监视的
``moved`` 上。静默看的本来就是槽位，闹钟随之重拨；套着的外层看到槽位变了，再往外说一层。设计在 :ref:`动静往外说一层`，规格在 :ref:`动静`，
约定的家在 workbench 的 ``.aktant/notifications/docs/design.md``。

* 说的一方在 ``src/loommux/observer/relay.py``：``cell``、``look``、``wait`` 在 kernel 里等时说，一秒至多一声，最后一声不吞。
* 命令那一半由 shellwork 照同一条约定说，在 shellwork#002 里做；在那以前，``shellwork.run(…, echo=False)`` 仍会误响。

新增测试 ``tests/test_relay.py``（三台套三台、登记成监视、节奏、谁不该说），``tests/test_reader.py`` 与 ``tests/test_kernel.py`` 各一条。
2026-12-14 另起临时的守护者实测：照上面的复现，14.2 秒以 ``reached`` 回来；里面动三秒后卡住，12.2 秒以 ``quiet`` 回来；短等一台卡住的
kernel，10.0 秒以 ``quiet`` 回来；里面 5 秒打了 9331 行，外面那一格多了 11 个版本。
