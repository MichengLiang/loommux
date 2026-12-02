# 015 终端帮助：正文是 Python 视角，终端读者要读到末尾才知道怎么敲；格子头选项不在 argparse 的 options 里

:发现: 2026-12-02，小汤，Hypermorph 打磨一轮的第 7 项读者实测
:代码版本: ``0eeb127``
:性质: 愿望
:影响: 只有 Bash 的 Agent 读帮助时要穿过 Python 的段落才找到终端的写法，对格子头选项能不能写在命令行上没有把握
:复测: ``4c0a79e`` 上仍复现：cell、look、wait 的 usage 与 options 里没有格子头选项；终端帮助的正文切掉了 :param 等字段，追加段说 until、on 只在 Python 里有；daemon create 之后先 wait 没有直写。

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

## 采纳

:采纳: 2026-12-02，小汤，小亮点拨“进了 kernel 自然就用 Python 的形式”之后

要做。小柚碰到的摩擦是真的，可根因不是记录里猜的“正文是 Python 视角”，而是说明没点出一件事：不管从哪扇门进来，交进去的格子都在 IPython 里，
kernel 里有 ``kernel_wait`` 的 Python 接口与 ``Kernels``（``tests/test_kernels.py`` 的
``test_a_kernel_creates_a_sibling_and_runs_a_cell_in_it`` 就在格子里 ``Kernels.create``、``kernel_wait.wait(b, kernel_wait.is_idle)``、
``kernel_wait.cell(b, ...)``）。终端与 MCP 的命令是从外面进门的路；进了门，要在格子里操控 kernel（开子 kernel、按条件等、往别的
kernel 交一格），写的就是正文里 Python 的那一套：句柄、``until``、``on``、``:param`` 与 ``:raises`` 对每扇门都是用得上的话。

记录里留着的疑问各自这样消掉：

* “正文是 Python 视角”与“顶层的 watches、Outputs、Kernels 是噪声”：不是噪声，缺的是那座桥。正文整段投给每扇门，字段不切
  （0eeb127 让终端切掉字段，这一刀收回；MCP 本来就是整段）；终端与 MCP 的追加段点明“进了格子就是 IPython，正文里 Python 的写法在格子里
  照样用”，取代“until、on 只在 Python 里有”这类把读者挡在门外的话。
* 格子头选项不在 usage 里：usage 行从 ``contract/header.py`` 的选项表生成，``NAME`` 在前、选项在后。不把它们注册进 argparse：
  argparse 自己写的 usage 把位置参数排在选项后面，教的顺序与“NAME 写在选项前面”相反，还要解析两遍。
* 申请以后要不要先 wait：只有终端缺。MCP 的 ``use(create=true)`` 等它启动好才交回，Python 的例子写着 ``await kernel_wait.wait(build)``；
  终端的 ``daemon create`` 按下就返回，终端的追加段写一句。
* “当前是终端”放在正文之前：不挪。读的模型读完整页；动手前最先看到的是 usage 行，把它补全就够。

设计写在 docs/explanation/guidance.rst：约束表加“每扇门的格子都在 IPython 里”这一条，“各门只在末尾追加”与“投影在哪里做”照改，
“考虑过、因何不取”记下“非 Python 的门切掉字段”。改完照同一个情景再做一次读者实测。

## 解决

:提交: 关闭本记录的那一个提交（``git log --follow --diff-filter=AR -G '^## 解决$' -- docs/issues/closed/015-terminal-help-python-voice.rst``）

分两个提交修：d8ef236 照采纳的设计改投影（正文整段交给每扇门、字段在内，0eeb127 切字段收回；终端与 MCP 的追加段点明“进了格子就是
IPython”；usage 行照格子头选项表写，NAME 在前；``--kernel`` 说三条共有的“哪一台 kernel”，MCP ``wait`` 的 ``kernel`` 参数取同一句；终端
写出 ``daemon create`` 之后接着 ``wait``），tests/test_cli.py 的 test_the_page_commands_borrow_their_words 核对帮助含 docstring 整段、
usage 以 ``kernel-wait <命令> [-h] NAME`` 开头并列出选项。

改完照同一个情景做了读者实测（小橙，只用 Bash、只读各级 --help，外加一步在 demo 里开子 kernel、让 demo 的变量拿到结果）：六步做完，
读到桥就把 Python 送进格子，没有哪段帮助“不是给 Bash 读者的”。剩下的两处摩擦在本提交补上：cell、look、wait 的 ``:returns:`` 指出
``output`` 与 ``reason``，cell 开子 kernel 的例子补一行 ``answer = (await kernel_wait.cell(build, "21 * 2")).output``（在临时守护者上
实跑，交回 ``'42\n'``）。推导与实测记在 docs/explanation/guidance.rst 的“进了格子就是 IPython”。
