# 宿主只会说 MCP 时：MCP 门

Claude Code 这类宿主只会说 MCP 时，它里面的 Agent 经守护者门上的 ``/mcp/`` 管自己的 kernel。思路与命令行一样：每样操作一个
工具，交回的醒来那一页与 IPython、命令行看到的逐字相同。不同的是会话记得默认：先 ``use`` 一台，此后交格子不用每次带名字。

## 连上

守护者开着（``kernel-wait serve``，默认听 ``127.0.0.1:8811``，MCP 门总带着）。在 Claude Code 里登记它：

.. code-block:: sh

   claude mcp add --transport http kernel-wait http://127.0.0.1:8811/mcp/

或者写进项目的 ``.mcp.json``：

.. code-block:: json

   {"mcpServers": {"kernel-wait": {"type": "http", "url": "http://127.0.0.1:8811/mcp/"}}}

IPython 里托管的守护者要自己造一个 MCP 门交给门与守护者两边（见“托管守护者，领 kernel”与规格的“托管”）。

## 一轮从头到尾

先声明这个会话用哪一台：

* ``use(name="小汤", create=true, cwd="/home/t103o/workbench/projects/x")``：申请一台新的并设为默认，等它启动好再交回。
* ``use(name="小汤")``：把一台已有的（比如上下文压缩以前用的那台）设为默认。
* ``use()``：问一句此刻的默认是哪台、守护者有哪些 kernel。默认记在服务器那一侧，Agent 的上下文压缩以后它还在。

然后交、看、等，说法都写在格子头里：

.. code-block:: text

   cell:  %%kernel_wait --wait 300 --silence 40
          import subprocess; subprocess.run(["uv", "run", "pytest", "-q"])
   look:  Outputs[3][-40:]
   wait:  timeout=600, silence=60

闹钟先响时那一格照常在跑，第一行写着 ``还在跑``，用 ``wait`` 接着等。查状态、读旧输出、在输出里找一个词，都是 ``look``
一段 Python；kernel 里的 ``Kernels`` 能问守护者别的事。

## 子 kernel 与别人的 kernel

往子 kernel 交一格，在格子头写完整的身份，它只管这一格，不改默认：

.. code-block:: text

   %%kernel_wait --kernel 小汤/build --wait 600
   ...

用 ``use(name="build", create=true, parent="小汤")`` 申请一个孩子时，默认随之换到孩子；只想开一台而不换默认，在默认的那一台里
写 ``await Kernels.create("build", parent=Kernels.name)``。看一眼别人的 kernel 也写 ``--kernel``：不设默认，就不算在用它。

## 在场

会话连着（宿主开着它的 ``GET`` 流）时，MCP 门替会话按住默认的那一台：管理员的看板上这一家算“有人在”，按离开多久回收时不会
收它。宿主退出，流断开，按住随之松开。换默认就换按住。管理员要收它，照常回收；之后再交格子，工具交回“默认的那一台已经不在
了，先 use”。
