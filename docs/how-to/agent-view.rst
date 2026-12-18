# 看 Agent 读到的那一页

醒来那一页只在等的那一方画出来：IPython 里是 ``await loommux.cell(...)`` 交回的 ``Wakeup``。命令行的 ``cell``、``look``、
``wait`` 把它打到 stdout；隔着网络的读者从门上的三条路由拿到它；交回的文字与 IPython 里显示的逐字相同。守护者与对象协议
交出的状态里，输出始终是原文。

## 在浏览器里

打开门的地址（守护进程默认 ``http://127.0.0.1:8811/``，先 ``just web`` 构建页面），在列表里点一台走进去，左边是这一生的格子：

* 点哪一格，或者按上下方向键换一格，右边就是它的代码与输出。没有点过时跟着最新的一格走。
* 输出那一栏右上角从“原文”切到“Agent 读到的”：一个字不改，就是这一格跑完时 Agent 读到的那一页。换到别的格子时仍看这一种；输出换成了
  提示语的，上面写着“太长，已省略”。Agent 自己交的、早先的格子都一样看得到。
* 想试一种写法会让 Agent 读到什么：在最下面写一格，第一行可以写格子头（``%%loommux --full-output``），运行以后照样切过去看。等多久、等哪几个
  监视是等的那一方的事，页面不等，格子头里写了也不起作用。

地址里写着看的是哪一格、哪一种（``#/kernels/1?cell=3&view=agent``），发给别人打开的是同一处。

闹钟先响时读到的“还在跑”与最后几行、等的监视各自那一段、末尾的 ``⏰`` 与 ``📬`` 属于那一次等待，翻回去的这一页里没有；要看它们，
用下面的路由等一次。

## 用 curl

.. code-block:: sh

   curl -s -X POST http://127.0.0.1:8811/kernels/1/cell \
        -H 'content-type: application/json' \
        -d '{"source": "for i in range(5000): print(i)"}'

交回 ``text/plain`` 的那一页。请求体的字段与 ``loommux.cell`` 的参数同名：``source``、``full_output``、``watches``、
``done_within``、``longest_quiet``；``/look`` 没有 ``watches``。这几样也可以写在 ``source`` 第一行的格子头里，两处都写时以请求体为准。
``/wait`` 接着等主壳此刻的这一格，或点名的监视：字段是 ``watches``、``done_within``、``longest_quiet``。

翻回去看第 3 格那时读到的那一页：

.. code-block:: sh

   curl -s http://127.0.0.1:8811/kernels/1/cells/3/page

交回 JSON：``blocks`` 是字块（``text``）与图片块（``mime``、``data``、``alt``），照先后；``omitted`` 说这一格的输出有没有换成提示语。
它不交格子，也不等。

这几条路由的回答：

* ``404``：没有这个号的 kernel，或写的不是号（``daemon``、``board`` 不是 kernel）。
* ``409``：kernel 此刻不能交，正文是原因，例如哪一格正在执行。
* ``422``：请求体不对，或格子头写错、格子头的 ``--kernel`` 指的是另一台；这时什么都不交。

连接断了就是走开，格子照常跑；还在跑的，之后用 ``/wait`` 接着等。

## 原文在哪

.. code-block:: sh

   curl -s http://127.0.0.1:8811/objects/1/snapshot

快照里 ``output`` 是最近一格的原文，整段，带着程序写的颜色。之前的格子在这一生的历史里：``history`` 命令，或 kernel 里的
``Out[n]``（见“看一眼、翻历史、读输出”）。
