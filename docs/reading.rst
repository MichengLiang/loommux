..
   这一页是配方：docparts reading 把零件按读的顺序拼成 docs/reading.txt，交给用这个工具的人或模型，常常整份注入提示词。
   放什么、零件怎么写才能拼进同一页，见 docparts 的《一份事实，按消费者拼》：
   /home/t103o/workbench/projects/docparts/docs/explanation/by-consumer.rst

   读者有三种，各拼一份（pyproject.toml 的 [tool.docparts] readings）。读者按动手之前要读什么来分，一种读者读不到别的两份：
   * reading：在 IPython 里托管守护者、用 Python 句柄的人与 Agent。托管的人就是守护者的主人，看板、回收与自动回收的策略
     归他，所以在这一份里。
   * reading-cli：只有一个 Bash 的 Agent 与终端前的人。
   * reading-mcp：经 MCP 管自己 kernel 的 Agent。工具的说明由 MCP 宿主从工具表交给它，可它写的格子跑在 kernel 里，监视、
     Out、Kernels 与环境的话只在这一页上。
   后两份共用醒来那一页、格子头、kernel 里读输出与登记监视；经 MCP 的另有 Kernels（开孩子而不换默认）与寄信。它们的工具与命令
   就是动手的入口，Python 的 cell、look、wait 与唤醒条件交不进去，所以 API 只列 kernel 里写代码时用的几样；环境的话是写环境
   工具的人的事，只在 reading 里。两位没在场的读者照读者的样子读过（2026-12-01），删掉的就是他们读了用不上的。
   “看 Agent 读到的那一页”写给在浏览器里、用 curl 调试那一页的人，不注入谁的提示词，留作文章，不进配方。

# loommux 的阅读文档

## 总览

.. automodule:: loommux

## 操作指南

.. include-section:: 托管守护者，领 kernel

.. include-section:: 交一格并等它
   :placement: sibling

.. include-section:: 看一眼、翻历史、读输出
   :placement: sibling

.. include-section:: kernel 里：监视、环境的话与别的 kernel
   :placement: sibling

.. include-section:: 和别的 kernel 前面的人说话
   :placement: sibling

## API

.. autofunction:: loommux.observer.waiting.cell

.. autofunction:: loommux.observer.waiting.look

.. autofunction:: loommux.observer.waiting.wait

.. autoclass:: loommux.observer.page.Wakeup
   :members: output, notices, overtaken_by
   :member-order: bysource

.. autofunction:: loommux.observer.conditions.is_idle

.. autofunction:: loommux.observer.conditions.watch_finished

.. autofunction:: loommux.observer.conditions.watch_part

.. autofunction:: loommux.observer.conditions.cell_part

.. autoclass:: loommux.keeper.kernel_object.kernel.Kernel()
   :members: submit, look, history, contents, interrupt, restart, recycle
   :member-order: bysource

.. autoexception:: loommux.contract.refusals.OperatedSinceError
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.HistoryCell
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.Line
   :show-inheritance:

.. autoclass:: loommux.keeper.kernel_object.state.Entry
   :show-inheritance:

.. autofunction:: loommux.keeper.application.daemon

.. autoclass:: loommux.keeper.daemon_object.Daemon()
   :members: create, refresh_code, set_recycle_when
   :member-order: bysource

.. autoexception:: loommux.contract.refusals.NoParentError
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.NoDirectoryError
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.KeeperLeavingError
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.KeeperOutdatedError
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.BrokenCodeError
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.TimelessPolicyError
   :show-inheritance:

.. autoclass:: loommux.keeper.housekeeping.selection.Filter
   :show-inheritance:

.. autoexception:: loommux.contract.refusals.AwayUndeclaredError
   :show-inheritance:

.. autoclass:: loommux.keeper.housekeeping.board.Board()
   :members: select

.. autoclass:: loommux.keeper.housekeeping.presence.Presence()
   :members: heartbeat

.. autoexception:: loommux.contract.refusals.NotAKernelError
   :show-inheritance:

.. autoclass:: loommux.in_kernel.prelude.watches.Watches()
   :members: start

.. autoclass:: loommux.in_kernel.prelude.outputs.Outputs()
   :members: raw, numbers
   :member-order: bysource

.. autoclass:: loommux.in_kernel.prelude.kernels.Kernels()
   :members: get, create
   :member-order: bysource

.. autofunction:: loommux.in_kernel.sideband.notify

.. autofunction:: loommux.in_kernel.sideband.speaker
