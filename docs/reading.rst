..
   这一页是配方：docparts reading 把零件按读的顺序拼成 docs/reading.txt，交给用这个工具的人或模型，常常整份注入提示词。
   放什么、零件怎么写才能拼进同一页，见 docparts 的《一份事实，按消费者拼》：
   /home/t103o/workbench/projects/docparts/docs/explanation/by-consumer.rst

# kernel-wait

## 总览

.. automodule:: kernel_wait

## 操作指南

.. include-section:: how-to/host.rst
   :target: 托管守护者，领 kernel

.. include-section:: how-to/cells.rst
   :target: 交一格并等它
   :placement: sibling

.. include-section:: how-to/look-and-history.rst
   :target: 看一眼、翻历史、读输出
   :placement: sibling

.. include-section:: how-to/agent-view.rst
   :target: 看 Agent 读到的那一页
   :placement: sibling

.. include-section:: how-to/command-line.rst
   :target: 只有一个 Bash 时：命令行
   :placement: sibling

.. include-section:: how-to/kernel-side.rst
   :target: kernel 里：监视、环境的话与别的 kernel
   :placement: sibling

## API

.. autofunction:: kernel_wait.observer.waiting.cell

.. autofunction:: kernel_wait.observer.waiting.look

.. autofunction:: kernel_wait.observer.waiting.wait

.. autoclass:: kernel_wait.observer.page.Wakeup
   :members: output, notices, overtaken_by
   :member-order: bysource

.. autofunction:: kernel_wait.observer.conditions.is_idle

.. autofunction:: kernel_wait.observer.conditions.watch_finished

.. autofunction:: kernel_wait.observer.conditions.watch_part

.. autofunction:: kernel_wait.observer.conditions.cell_part

.. autoclass:: kernel_wait.keeper.kernel.Kernel()
   :members: submit, look, history, interrupt, restart, recycle
   :member-order: bysource

.. autoexception:: kernel_wait.contract.refusals.OperatedSinceError
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.state.Entry
   :show-inheritance:

.. autofunction:: kernel_wait.keeper.application.daemon

.. autoclass:: kernel_wait.keeper.daemon_object.Daemon()
   :members: create, set_recycle_when
   :member-order: bysource

.. autoexception:: kernel_wait.contract.refusals.NameTakenError
   :show-inheritance:

.. autoexception:: kernel_wait.contract.refusals.SlashInNameError
   :show-inheritance:

.. autoexception:: kernel_wait.contract.refusals.NoParentError
   :show-inheritance:

.. autoexception:: kernel_wait.contract.refusals.TimelessPolicyError
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.selection.Filter
   :show-inheritance:

.. autoexception:: kernel_wait.contract.refusals.AwayUndeclaredError
   :show-inheritance:

.. autoclass:: kernel_wait.keeper.board.Board()
   :members: select

.. autoclass:: kernel_wait.keeper.presence.Presence()
   :members: heartbeat

.. autoexception:: kernel_wait.contract.refusals.NotAKernelError
   :show-inheritance:

.. autoclass:: kernel_wait.in_kernel.watches.Watches()
   :members: start

.. autoclass:: kernel_wait.in_kernel.history.Outputs()
   :members: raw, numbers
   :member-order: bysource

.. autoclass:: kernel_wait.in_kernel.kernels.Kernels()
   :members: get, create
   :member-order: bysource

.. autofunction:: kernel_wait.in_kernel.sideband.notify

.. autofunction:: kernel_wait.in_kernel.sideband.speaker
