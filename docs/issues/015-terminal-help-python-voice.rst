# 015 终端帮助：正文是 Python 视角，终端读者要读到末尾才知道怎么敲；格子头选项不在 argparse 的 options 里

:发现: 2026-12-02，小汤，Hypermorph 打磨一轮的第 7 项读者实测
:代码版本: ``0eeb127``
:性质: 愿望
:影响: 只有 Bash 的 Agent 读帮助时要穿过 Python 的段落才找到终端的写法，对格子头选项能不能写在命令行上没有把握

## 现象

2026-12-02 读者实测（伙伴小柚，只读 kernel-wait 各级 ``--help``，扮只有 Bash 的 Agent，情景：申请 demo、跑一段约 40 秒每 5 秒打印的循环、跑着时看一个变量、
拿结果、回收）。她只读帮助就做完了整件事，reST 记号原样印着“几乎不妨碍”；摩擦都在内容上（kernel-wait 0eeb127、Hypermorph 2c3282de）：

* ``cell``、``look``、``wait`` 的正文是 IPython 的样子：``wait`` 里讲 ``until``、``handle``、``on``、``timeout=170``；``cell`` 整段“什么时候登记监视、开子 kernel”是
  ``watches.start``、``Kernels.create`` 这些 kernel 里的 Python。“当前是终端”那一段（NAME 写在选项前、源码走 stdin、选项可以写在命令行上）是终端读者最要紧的，
  却在很长的正文之后。
* ``cell``、``look``、``wait`` 的 usage 行是 ``kernel-wait wait [-h] NAME``，``options:`` 栏里只有 ``-h``、``--source``；``--wait``、``--silence``、``--watch``、
  ``--kernel``、``--full-output`` 只在末尾手写的“选项与源码第一行的 %%kernel_wait 是同一个语法”一块里，她“依文字推断这些选项可用，但有点没把握”。
* ``daemon create`` 之后要不要先 ``wait`` 等它启动好，没有一处直接写着；她从 ``wait`` 的“kernel 还在启动或重启时，先等它启动好”推出来。
* 顶层帮助里 ``Outputs[n]``、``watches``、``Kernels``、``display()`` 这些对她是噪声（要进 kernel 里才有意义）。

回信全文在 Hypermorph 仓库的 tmp/小柚-e72a3c8f-7/回信.md（tmp 随这次工作清掉，要点已在上面）。

## 修复要守住的

* 设计是 docs/explanation/guidance.rst 的“一份正文，各扇门只在末尾追加自己的”。上面几条是那条设计在终端这扇门上的代价：先判断是追加段的位置与内容
  （例如“当前是终端”放在正文之前、写出申请以后先 wait）就够，还是要重新推这一节；推之前读那一节的“考虑过、因何不取”（每扇门写一份合身的说明被否过）。
* 格子头选项出现在 argparse 的 usage 与 options 里，或者 usage 行明说“选项见下”，读的人不必推断。
* 改完照同一个情景再做一次读者实测。
