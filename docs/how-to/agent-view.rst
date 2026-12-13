# 看 Agent 读到的那一页

醒来那一页只在等的那一方画出来：IPython 里是 ``await loommux.cell(...)`` 交回的 ``Wakeup``。命令行的 ``cell``、``look``、
``wait`` 把它打到 stdout；隔着网络的读者从门上的三条路由拿到它；交回的文字与 IPython 里显示的逐字相同。守护者与对象协议
交出的状态里，输出始终是原文。

## 在浏览器里

打开门的地址（守护进程默认 ``http://127.0.0.1:8811/``，先 ``just web`` 构建页面），进“Agent 视角”：

* 选一个 kernel，写一格，第一行可以写格子头，与 Agent 写的一样（``%%loommux --full-output --wait 60 --watch test``）。
* “交一格并等”或“看一眼并等”：下面原样显示门交回的那一页，一个字不改；旁边是这一格的原文与它的行数、字数，省略了什么、
  提示语怎么写，并排对照。
* “不等了”就是走开：门里替你等的那一次随之取消，交出去的格子照常跑。

“Kernel”那一页看的是此刻：每个 kernel 的最近一格写成 ``In [n]:``，代码下面是整段的原文，人自己滚着看。点表里的号进
这一台自己的一页：这一生的每一格都在左边，输出那一栏能切到“Agent 读到的”，Agent 自己交的、早先的格子也一样。

## 用 curl

.. code-block:: sh

   curl -s -X POST http://127.0.0.1:8811/kernels/1/cell \
        -H 'content-type: application/json' \
        -d '{"source": "for i in range(5000): print(i)"}'

交回 ``text/plain`` 的那一页。请求体的字段与 ``loommux.cell`` 的参数同名：``source``、``full_output``、``watches``、
``timeout``、``silence``；``/look`` 没有 ``watches``。这几样也可以写在 ``source`` 第一行的格子头里，同一个说法只在一处说。
``/wait`` 接着等主壳此刻的这一格，或点名的监视：字段是 ``watches``、``timeout``、``silence``。

翻回去看第 3 格那时读到的那一页：

.. code-block:: sh

   curl -s http://127.0.0.1:8811/kernels/1/cells/3/page

交回 JSON：``blocks`` 是字块（``text``）与图片块（``mime``、``data``、``alt``），照先后；``omitted`` 说这一格的输出有没有换成提示语。
它不交格子，也不等。

这几条路由的回答：

* ``404``：没有这个号的 kernel，或写的不是号（``daemon``、``board`` 不是 kernel）。
* ``409``：kernel 此刻不能交，正文是原因，例如哪一格正在执行。
* ``422``：请求体不对，或格子头写错、同一个说法两处都说了；这时什么都不交。

连接断了就是走开，格子照常跑；还在跑的，之后用 ``/wait`` 接着等。

## 原文在哪

.. code-block:: sh

   curl -s http://127.0.0.1:8811/objects/1/snapshot

快照里 ``output`` 是最近一格的原文，整段，带着程序写的颜色。之前的格子在这一生的历史里：``history`` 命令，或 kernel 里的
``Outputs[n]``（见“看一眼、翻历史、读输出”）。
