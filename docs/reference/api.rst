# API 参考

对象的说明写在源码的 docstring 里，这一页从那里取。设计见 :doc:`../explanation/design`，每个对象、命令与消息的准确
含义见 :doc:`spec`。

## 守护者

托管它的应用（``kernel_wait.keeper.application``）与申请 kernel 的地方（``kernel_wait.keeper.daemon_object``）。

.. autofunction:: kernel_wait.keeper.application.daemon

.. autoclass:: kernel_wait.keeper.daemon_object.Daemon()
   :members:
   :member-order: bysource

.. autoexception:: kernel_wait.contract.refusals.NameTakenError
   :show-inheritance:

## kernel 对象

一个 kernel 的此刻与它的命令（``kernel_wait.keeper.kernel``）：句柄由 ``client.get(名字)`` 取得，命令经句柄调用。

.. autoclass:: kernel_wait.keeper.kernel.Kernel()
   :members: submit, look, history, interrupt, restart, recycle
   :member-order: bysource

.. autoexception:: kernel_wait.contract.refusals.OperatedSinceError
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.state.Cell
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.state.Watch
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.state.Entry
   :show-inheritance:

## 观察者的等

``kernel_wait.observer.waiting``：交一格、看一眼并等它，或者照自己的唤醒条件等。

.. autofunction:: kernel_wait.observer.waiting.cell

.. autofunction:: kernel_wait.observer.waiting.look

.. autofunction:: kernel_wait.observer.waiting.wait

.. autoclass:: kernel_wait.observer.page.Wakeup
   :members: output, notices, overtaken_by
   :member-order: bysource

唤醒条件与看的那一部分：

.. autofunction:: kernel_wait.observer.conditions.is_idle

.. autofunction:: kernel_wait.observer.conditions.cell_finished

.. autofunction:: kernel_wait.observer.conditions.cell_settled

.. autofunction:: kernel_wait.observer.conditions.watch_finished

.. autofunction:: kernel_wait.observer.conditions.glance_finished

.. autofunction:: kernel_wait.observer.conditions.cell_part

.. autofunction:: kernel_wait.observer.conditions.watch_part

.. autofunction:: kernel_wait.observer.conditions.glance_part

## 看板

``kernel_wait.keeper.board``：各 kernel 此刻在干什么、占多少。

.. autoclass:: kernel_wait.keeper.board.Board()

.. autoclass:: kernel_wait.keeper.board.Row
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.board.Summary
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.board.Usage
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.board.Machine
   :show-inheritance:

## 格子头

``kernel_wait.contract.header``：``%%kernel_wait`` 的语法与选项的说明，交格子的一方、kernel、观察者与命令行共用这一份。

.. autoclass:: kernel_wait.contract.header.Header
   :members:

.. autofunction:: kernel_wait.contract.header.read

.. autofunction:: kernel_wait.contract.header.parse

.. autofunction:: kernel_wait.contract.header.options_help

.. autofunction:: kernel_wait.contract.header.option_help

.. autofunction:: kernel_wait.contract.header.same_kernel

.. autodata:: kernel_wait.contract.header.Reader

.. autoexception:: kernel_wait.contract.header.HeaderError
   :show-inheritance:

## MCP 门

``kernel_wait.door.mcp``：宿主只会说 MCP 的 Agent 经它管自己的 kernel。工具与拒绝的原话见 :doc:`spec` 的“MCP 门”。

.. autoclass:: kernel_wait.door.mcp.door.McpDoor
   :members: app, serving
   :member-order: bysource

## kernel 里

开机时装进每个 kernel 的东西：命名空间里的 ``watches`` 与 ``Outputs``，环境说话用的 ``notify`` 与 ``speaker``。

.. autoclass:: kernel_wait.in_kernel.watches.Watches()
   :members: start
   :member-order: bysource

.. autoclass:: kernel_wait.in_kernel.watches.Watch()
   :members: cancel

.. autoclass:: kernel_wait.in_kernel.history.Outputs()
   :members: raw, numbers
   :member-order: bysource

.. autofunction:: kernel_wait.in_kernel.sideband.notify

.. autofunction:: kernel_wait.in_kernel.sideband.speaker
