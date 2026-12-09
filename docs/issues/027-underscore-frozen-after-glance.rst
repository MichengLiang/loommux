# 027 前台停在开头钩子里时插入一眼，此后这一生的 _ 不再更新

:发现: 2026-12-09，小汤，审读 loommux#025 的背对背推导时照伙伴的发现复现
:代码版本: ``05c3916``
:影响: 一眼与停在钩子里的前台交错以后，_、__、___ 停在旧值，用 _ 接着算的人拿到的是错的东西
:涉及: ``src/loommux/in_kernel/underscore.py:56-78``
:相关: loommux#008 同一处

## 现象与复现

前台的一格停在 ``pre_run_cell`` 的钩子里时插入一眼，之后这一生的 ``_`` 再也不更新。新开的子 kernel 里（每轮一台新的）：

.. code-block:: python

   # 开机后的第一格：一个等门的钩子，带记号的格子停在 pre_run_cell 里
   def _held(info):
       if "# held" in (info.raw_cell or ""):
           open(reached, "w").close()
           while not os.path.exists(door):
               time.sleep(0.01)
   get_ipython().events.register("pre_run_cell", _held)

   # 外面：交 "[6*7]  # held"，等 reached 出现；（可选）看一眼 "[1 + 1]"；再写 door；等这一格结束；交 "print([_, __, ___])"

.. code-block:: text

   不插一眼：[[42], '', '']
   插一眼：  ['', '', '']

同一台 kernel 里插过一眼以后，后面的表达式格子也不再进 ``_``（2026-12-09 实测：之后两轮 ``6*7`` 都停在插眼之前的值）。普通的格子
``[1]``、``[2]``、``[3]`` 一路下来是 ``[[3], [2], [1]]``，正常。

## 原因

IPython 9.19.1 的 ``DisplayHook.update_user_ns`` 只在 ``user_ns`` 里的 ``_``、``__``、``___`` 仍是它自己上次写下的对象时才更新它们：
写下时经 ``shell.push(..., interactive=False)`` 记进 ``user_ns_hidden``，下次比较 ``user_ns_hidden[name] is user_ns[name]``，不同就当作用户
自己赋过 ``_``，从此不覆盖（读源码）。一眼的值经 displayhook 写进了 ``user_ns`` 与 ``user_ns_hidden``；``in_kernel/underscore.py``
在一眼结束时把 ``user_ns`` 里的三个名字换回去，``user_ns_hidden`` 与 displayhook 自己的 ``_``、``__``、``___`` 没换回，两边从此对不上
（推断：由源码与现象一致得出，没有逐个打印核对）。不停在钩子里时一眼与前台不交错，这条路走不到。与 loommux#008 同一处。

2026-12-09 小棉在背对背推导 loommux#025 时先看到（她说基线如此），小汤照上面复现。

## 修复要守住的

* 一眼与前台怎样交错，一眼结束以后 ``_`` 仍是前台最近一格的值，之后的表达式格子照常进 ``_``、``__``、``___``。
* 用户自己赋的 ``_`` 照旧不被覆盖。
