..
   配方：只有一个 Bash、用命令行的 Agent 与人动手之前读的一页。几种读者各拼一份、为什么这样分，见 docs/reading.rst 开头的注释。

# loommux：只有一个 Bash

## 总览

.. automodule:: loommux

## 操作指南

.. include-section:: how-to/command-line.rst
   :target: 只有一个 Bash 时：命令行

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

## API

.. autoclass:: loommux.in_kernel.watches.Watches()
   :members: start

.. autoclass:: loommux.in_kernel.history.Outputs()
