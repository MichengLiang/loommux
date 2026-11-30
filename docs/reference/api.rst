# API 参考

对象的说明写在源码的 docstring 里，这一页从那里取。设计见 :doc:`../explanation/design`，每个对象、命令与消息的准确
含义见 :doc:`spec`。

## 守护者

托管它的应用与申请 kernel 的地方（``kernel_wait.application``）。

.. autofunction:: kernel_wait.application.daemon

.. autoclass:: kernel_wait.application.Daemon()
   :members:
   :member-order: bysource

.. autoexception:: kernel_wait.application.NameTakenError
   :show-inheritance:

## kernel 对象

一个 kernel 的此刻与它的命令（``kernel_wait.kernel``）：句柄由 ``client.get(名字)`` 取得，命令经句柄调用。

.. autoclass:: kernel_wait.kernel.Kernel()
   :members: submit, look, history, interrupt, restart, recycle
   :member-order: bysource

.. autoexception:: kernel_wait.kernel.OperatedSinceError
   :show-inheritance:

.. autoclass:: kernel_wait.kernel.Cell
   :show-inheritance:

.. autoclass:: kernel_wait.kernel.Watch
   :show-inheritance:

.. autoclass:: kernel_wait.kernel.Entry
   :show-inheritance:

## 观察者的等

``kernel_wait.waiting``：交一格、看一眼并等它，或者照自己的唤醒条件等。

.. autofunction:: kernel_wait.waiting.cell

.. autofunction:: kernel_wait.waiting.look

.. autofunction:: kernel_wait.waiting.wait

.. autoclass:: kernel_wait.waiting.Wakeup
   :members: output, notices, overtaken_by
   :member-order: bysource

唤醒条件与看的那一部分：

.. autofunction:: kernel_wait.waiting.is_idle

.. autofunction:: kernel_wait.waiting.cell_finished

.. autofunction:: kernel_wait.waiting.cell_settled

.. autofunction:: kernel_wait.waiting.watch_finished

.. autofunction:: kernel_wait.waiting.glance_finished

.. autofunction:: kernel_wait.waiting.cell_part

.. autofunction:: kernel_wait.waiting.watch_part

.. autofunction:: kernel_wait.waiting.glance_part

## 看板

``kernel_wait.board``：各 kernel 此刻在干什么、占多少。

.. autoclass:: kernel_wait.board.Board()

.. autoclass:: kernel_wait.board.Row
   :show-inheritance:

.. autoclass:: kernel_wait.board.Summary
   :show-inheritance:

.. autoclass:: kernel_wait.board.Usage
   :show-inheritance:

.. autoclass:: kernel_wait.board.Machine
   :show-inheritance:

## 格子头

``kernel_wait.header``：``%%kernel_wait`` 的语法与选项的说明，交格子的一方、kernel、观察者与命令行共用这一份。

.. autoclass:: kernel_wait.header.Header
   :members:

.. autofunction:: kernel_wait.header.read

.. autofunction:: kernel_wait.header.parse

.. autofunction:: kernel_wait.header.options_help

.. autofunction:: kernel_wait.header.option_help

.. autofunction:: kernel_wait.header.same_kernel

.. autodata:: kernel_wait.header.Reader

.. autoexception:: kernel_wait.header.HeaderError
   :show-inheritance:

## MCP 门

``kernel_wait.mcp``：宿主只会说 MCP 的 Agent 经它管自己的 kernel。工具与拒绝的原话见 :doc:`spec` 的“MCP 门”。

.. autoclass:: kernel_wait.mcp.McpDoor
   :members: app, serving
   :member-order: bysource

## kernel 里

开机时装进每个 kernel 的东西：命名空间里的 ``watches`` 与 ``Outputs``，环境说话用的 ``notify`` 与 ``speaker``。

.. autoclass:: kernel_wait.watches.Watches()
   :members: start
   :member-order: bysource

.. autoclass:: kernel_wait.watches.Watch()
   :members: cancel

.. autoclass:: kernel_wait.history.Outputs()
   :members: raw, numbers
   :member-order: bysource

.. autofunction:: kernel_wait.sideband.notify

.. autofunction:: kernel_wait.sideband.speaker
