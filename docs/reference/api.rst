# API 参考

对象的说明写在源码的 docstring 里，这一页从那里取。设计见 :ref:`loommux 的设计：为什么是这个形状`，每个对象、命令与消息的准确
含义见 :ref:`loommux 规格`。

## 守护者

托管它的应用（``loommux.keeper.application``）与申请 kernel 的地方（``loommux.keeper.daemon_object``）。

.. autofunction:: loommux.keeper.application.daemon

.. autoclass:: loommux.keeper.daemon_object.Daemon()
   :members:
   :member-order: bysource

## kernel 对象

一个 kernel 的此刻与它的命令（``loommux.keeper.kernel_object.kernel``）：句柄由 ``client.get(号)`` 取得，命令经句柄调用。

.. autoclass:: loommux.keeper.kernel_object.kernel.Kernel()
   :members: submit, look, history, contents, interrupt, post, set_description, restart, recycle
   :member-order: bysource

.. autoexception:: loommux.contract.refusals.LetterTooLongError
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.OperatedSinceError
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.Cell
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.Watch
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.HistoryCell
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.Line
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.Entry
   :show-inheritance:

## 观察者的等

``loommux.observer.waiting``：交一格、看一眼并等它，或者照自己的唤醒条件等。

.. autofunction:: loommux.observer.waiting.cell

.. autofunction:: loommux.observer.waiting.look

.. autofunction:: loommux.observer.waiting.wait

.. autoclass:: loommux.observer.page.Wakeup
   :members: output, notices, overtaken_by
   :member-order: bysource

唤醒条件与看的那一部分：

.. autofunction:: loommux.observer.conditions.is_idle

.. autofunction:: loommux.observer.conditions.cell_finished

.. autofunction:: loommux.observer.conditions.cell_settled

.. autofunction:: loommux.observer.conditions.watch_finished

.. autofunction:: loommux.observer.conditions.glance_finished

.. autofunction:: loommux.observer.conditions.cell_part

.. autofunction:: loommux.observer.conditions.watch_part

.. autofunction:: loommux.observer.conditions.glance_part

## 看板

``loommux.keeper.housekeeping.board``：各 kernel 此刻在干什么、占多少。

.. autoclass:: loommux.keeper.housekeeping.board.Board()

.. autoclass:: loommux.keeper.housekeeping.board.Row
   :show-inheritance:

.. autoclass:: loommux.keeper.housekeeping.board.Summary
   :show-inheritance:

.. autoclass:: loommux.keeper.housekeeping.board.Usage
   :show-inheritance:

.. autoclass:: loommux.keeper.housekeeping.board.Machine
   :show-inheritance:

## 格子头

``loommux.contract.header``：``%%loommux`` 的语法与选项的说明，交格子的一方、kernel、观察者与命令行共用这一份。

.. autoclass:: loommux.contract.header.Header
   :members:

.. autofunction:: loommux.contract.header.read

.. autofunction:: loommux.contract.header.parse

.. autofunction:: loommux.contract.header.options_help

.. autofunction:: loommux.contract.header.option_help

.. autofunction:: loommux.contract.header.same_kernel

.. autodata:: loommux.contract.header.Reader

.. autoexception:: loommux.contract.header.HeaderError
   :show-inheritance:

## MCP 门

``loommux.door.mcp``：宿主只会说 MCP 的 Agent 经它管自己的 kernel。工具与拒绝的原话见 :ref:`loommux 规格::MCP 门`。

.. autoclass:: loommux.door.mcp.door.McpDoor
   :members: app, serving
   :member-order: bysource

## kernel 里

开机时装进每个 kernel 的东西：命名空间里的 ``watches``、``Out`` 与 ``Kernels``，环境说话用的 ``notify`` 与 ``speaker``。

.. autoclass:: loommux.in_kernel.prelude.watches.Watches()
   :members: start
   :member-order: bysource

.. autoclass:: loommux.in_kernel.prelude.watches.Watch()
   :members: cancel

.. autoclass:: loommux.in_kernel.prelude.outputs.Outputs()
   :members: raw, numbers
   :member-order: bysource

.. autoclass:: loommux.in_kernel.prelude.kernels.Kernels()
   :members: get, create, post, set_description
   :member-order: bysource

.. autofunction:: loommux.in_kernel.sideband.notify

.. autofunction:: loommux.in_kernel.sideband.speaker
