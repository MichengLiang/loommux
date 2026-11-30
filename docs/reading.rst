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

.. autofunction:: kernel_wait.waiting.cell

.. autofunction:: kernel_wait.waiting.look

.. autofunction:: kernel_wait.waiting.wait

.. autoclass:: kernel_wait.waiting.Wakeup
   :members: output, notices, overtaken_by
   :member-order: bysource

.. autofunction:: kernel_wait.waiting.is_idle

.. autofunction:: kernel_wait.waiting.watch_finished

.. autofunction:: kernel_wait.waiting.watch_part

.. autofunction:: kernel_wait.waiting.cell_part

.. autoclass:: kernel_wait.kernel.Kernel()
   :members: submit, look, history, interrupt, restart, recycle
   :member-order: bysource

.. autoexception:: kernel_wait.kernel.OperatedSinceError
   :show-inheritance:

.. autoclass:: kernel_wait.kernel.Entry
   :show-inheritance:

.. autofunction:: kernel_wait.application.daemon

.. autoclass:: kernel_wait.application.Daemon()
   :members: create, set_recycle_when
   :member-order: bysource

.. autoexception:: kernel_wait.application.NameTakenError
   :show-inheritance:

.. autoexception:: kernel_wait.application.SlashInNameError
   :show-inheritance:

.. autoexception:: kernel_wait.application.NoParentError
   :show-inheritance:

.. autoexception:: kernel_wait.application.TimelessPolicyError
   :show-inheritance:

.. autoclass:: kernel_wait.selection.Filter
   :show-inheritance:

.. autoexception:: kernel_wait.selection.AwayUndeclaredError
   :show-inheritance:

.. autoclass:: kernel_wait.board.Board()
   :members: select

.. autoclass:: kernel_wait.presence.Presence()
   :members: heartbeat

.. autoexception:: kernel_wait.presence.NotAKernelError
   :show-inheritance:

.. autoclass:: kernel_wait.watches.Watches()
   :members: start

.. autoclass:: kernel_wait.history.Outputs()
   :members: raw, numbers
   :member-order: bysource

.. autoclass:: kernel_wait.kernels.Kernels()
   :members: get, create
   :member-order: bysource

.. autofunction:: kernel_wait.sideband.notify

.. autofunction:: kernel_wait.sideband.speaker
