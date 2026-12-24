# 009 上一格以分号结尾时，看一眼里表达式的值不显示

:发现: 2026-12-01，小汤，架构整理第 6 项实测监视指南时
:代码版本: ``478e5c3``
:性质: 缺陷
:影响: 看一眼交回空页，使用者以为表达式没有值；指南教的 watches.start(...); 之后每一眼都撞上
:涉及: ``src/kernel_wait/in_kernel/underscore.py``

## 现象与复现

上一格前台格子以分号结尾时，看一眼里最后一行表达式的值不显示，交回的那一页只有 ``看一眼 · 3 ms``。上一格不以分号结尾时照常。
与监视无关：起初在登记监视以后撞上，只因为指南教的 ``watches.start(...);`` 末尾有分号。

新起的守护进程上（2026-12-01，kernel-wait ``478e5c3``，IPython 9.19.1，ipykernel 7.4.0）：

.. code-block:: text

   $ kernel-wait cell howto <<< 'x = 1;'
   In [8] · 3 ms
   $ kernel-wait look howto --source '1 + 1'
   看一眼 · 2 ms
   $ kernel-wait cell howto <<< 'x = 2'
   In [9] · 3 ms
   $ kernel-wait look howto --source '1 + 1'
   看一眼 · 3 ms:
   2

接在 kernel 的 IOPub 上看：第一次看一眼的消息只有 busy、execute_input、idle，kernel 根本没发 ``execute_result``。

## 原因

实测：IPython 的 ``DisplayHook.__call__`` 在 ``quiet()`` 为真时什么都不做；``quiet()`` 判断“输入以分号结尾”读的是
``shell.history_manager.input_hist_parsed[-1]``，即历史里最后一格（IPython 9.19.1 的 ``core/displayhook.py``）。看一眼是
``store_history=False`` 的执行，不进历史，于是判断用的是上一格前台格子的分号。反过来，看一眼自己以分号结尾（``1 + 1;``）而
上一格没有时，值照样显示。

这是 IPython 的缺陷：任何 ``store_history=False`` 的执行都受它影响。看一眼正是这样的执行。

## 修复要守住的

* 看一眼的值显示与否只看这一眼自己的源码：上一格以分号结尾时 ``1 + 1`` 交回 ``2``；这一眼自己以分号结尾时不显示。
* 前台格子照旧：以分号结尾的格子不显示它的值。
* 一眼在子壳的线程里跑，前台可能同时在跑：判断按线程分开，不能互相借用（与 :ref:`看一眼：不走格子的一扇门` 里 ``_`` 的那条同类）。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/009-glance-quiet-after-semicolon.rst``）

新扩展 ``src/kernel_wait/in_kernel/quiet.py``（守护者以 ``--ext kernel_wait.in_kernel.quiet`` 装进每个 kernel）：``pre_run_cell`` 对不进历史的执行按线程记下 ``shell.transform_cell(raw_cell)``，包住 ``displayhook.quiet``，那个线程有记下的源码就按它判断分号，否则照 IPython 读历史；``post_run_cell`` 摘掉。用转换以后的源码，是因为上游 ipython#14163 改读正在执行的那一格时读的是没转换的源码，魔法命令那一行分词出错而被撤回（ipython#14195、#14198）。新增 ``tests/test_look.py`` 的 ``test_a_looks_semicolon_is_its_own_not_the_last_cells``：上一格以分号结尾时一眼 ``1 + 1`` 交回 ``2``；一眼自己以分号结尾时不显示；前台以分号结尾的格子照旧不显示；``%pwd`` 的一眼照常显示。修复之前它在第一条断言上失败（交回空页）。规格“kernel 里”“kernel 进程”、life.rst 的扩展清单与 glance.rst 的“不留痕迹”一并写上。
