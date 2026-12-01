# 013 看一眼抢走前台正在画的图

:发现: 2026-12-02，小禾在看图一轮的方案评审里复现，小汤在新进程里再复现
:代码版本: ``d3f954f``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:影响: 前台画图的同时看一眼，前台的图进了那一眼的输出、前台的图被关掉；看图以后，这张图会作为图片交给看一眼的人
:涉及: ``src/kernel_wait/in_kernel/quiet.py``、``docs/explanation/glance.rst``

## 现象与复现

前台一格画了图、还没结束时看一眼，图被冲进那一眼的输出，前台的图随之关掉。复现（新进程，托管一个守护者，
``tmp/看图-一眼抢图/repro.py``）：

.. code-block:: python

   await kernel_wait.cell(k, "import matplotlib.pyplot as plt, anyio")
   await k.submit("fig = plt.figure(); plt.plot([1,2,3])\nawait anyio.sleep(3)\n"
                  "print('fignums', plt.get_fignums(), 'lines', len(fig.axes[0].lines) if fig.axes else 0)")
   await anyio.sleep(1.5)
   g = await kernel_wait.look(k, "1 + 1")

当时的输出::

   glance output: '2\n<Figure size 640x480 with 1 Axes>\n'
   cell output:   'fignums [] lines 1\n'

一眼的输出里多了前台那张图；前台醒来时 ``plt.get_fignums()`` 是空的，图已被关掉（``fig`` 这个变量还握着对象，所以 ``lines``
还是 1）。图今天只以 ``text/plain`` 进输出，所以只多一行字；看图那一轮以后，这一张图会作为图片交到看一眼的人眼前。

## 原因

matplotlib 的 inline 后端把 ``flush_figures`` 挂在 IPython 的 ``post_execute`` 上（``matplotlib_inline/backend_inline.py:180``）：
它把所有开着的图展示出去、再关掉。看一眼在子壳里执行，执行完同样触发 ``post_execute``，于是前台开着的图被这一眼冲走（读码，
复现与它一致）。这违反“看一眼不打扰前台”（:ref:`看一眼：不走格子的一扇门`）。

方案评审的伙伴在原型里验证过一个修法：把挂上的 ``flush_figures`` 换成只在主线程执行的那一个。之后一眼 ``1 + 1`` 不再抢图，前台
保住了它的图，一眼里显式 ``display(fig)`` 照常出图（实测，原型在 ``tmp/小禾-753057ac-2/glance_fix.py``）。它也记下了几处要定的：
``flush_figures`` 在后端第一次被解析时才挂上（``plt.figure()`` 或导入 ``backend_inline``），只导入 ``pyplot``、开机文件阶段都还没有
它，扩展不能为此在开机时导入 matplotlib；以后 ``%matplotlib inline`` 会不会把原版再挂回来，没有测；一眼里 ``plt.show()`` 仍会连前台
的图一起冲走（推断）。

## 修复要守住的

* 看一眼之后，前台开着的图仍开着，前台这一格结束时照常冲出来，进前台这一格的输出。
* 一眼里显式 ``display(fig)`` 的图照常进这一眼的输出。
* kernel 开机不为此导入 matplotlib（:ref:`约束 <代码住在哪里：按进程分包，合同守着方向::约束>` 的开机预算）。
