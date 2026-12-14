..
   配方：经 MCP 管自己 kernel 的 Agent 动手之前读的一页。几种读者各拼一份、为什么这样分，见 docs/reading.rst 开头的注释。

# loommux：经 MCP

## 总览

.. automodule:: loommux

## 操作指南

.. include-section:: how-to/mcp.rst
   :target: 宿主只会说 MCP 时：MCP 门

.. include-section:: how-to/cells.rst
   :target: 读醒来那一页
   :placement: sibling

.. include-section:: how-to/cells.rst
   :target: 格子头：在格子里说怎样交付、怎样等
   :placement: sibling

.. include-section:: how-to/look-and-history.rst
   :target: 在 kernel 里读输出
   :placement: sibling

.. include-section:: how-to/kernel-side.rst
   :target: 把一段文字原样当作一个值：heredoc
   :placement: sibling

.. include-section:: how-to/kernel-side.rst
   :target: 登记监视
   :placement: sibling

.. include-section:: how-to/kernel-side.rst
   :target: 管别的 kernel：Kernels
   :placement: sibling

.. include-section:: how-to/letters.rst
   :target: 和别的 kernel 前面的人说话
   :placement: sibling

## API

.. autoclass:: loommux.in_kernel.watches.Watches()
   :members: start

.. autoclass:: loommux.in_kernel.history.Outputs()

.. autoclass:: loommux.in_kernel.kernels.Kernels()
   :members: get, create
   :member-order: bysource
