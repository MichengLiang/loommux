# 在这个项目上干活

这一篇给改 kernel-wait 的人，不进阅读文档。

## 先读什么

先读 :doc:`../explanation/design`（为什么是这个形状），再查 :doc:`../reference/spec`（每个对象、命令与消息的准确含义）。
``docs/map.rst`` 是每个文件一行的地图，:doc:`../reference/api` 从 docstring 取出全部公开对象。

## 工作台

在 IPython kernel 里接着干这个项目，kernel 新开或重启以后：

.. code-block:: text

   %run /home/t103o/workbench/poc/kernel-wait/maintenance/workbench.ipy

它重建路径、命令对象、受检提交（门禁是 ``just check``）与上游订阅。订阅的是 kernel-wait 还在等的上游讨论串：修好以后这里有
东西要删或要改的那几个，每一条为什么在等写在配方里。哪一个有了动静，单元格末尾提醒一行，并指到引用它的地方，所以文档与
代码里引用上游写完整链接。

主 kernel 不 import 正在改的 ``kernel_wait``：已经加载的类对不上改过的模块。试改过的代码走新进程（``just check``、``just story``）
或子 kernel。

## 命令

.. code-block:: sh

   just check     # docparts check：代码、测试、地图、文章、文章里的例子、源码包；输入没变时只报一行
   just map       # 改了源码以后重算 docs/map.rst
   just reading   # 改了操作指南或 docstring 以后重写 docs/reading.txt
   just story     # 旅程：起真实的守护者与 kernel 把故事走一遍，每一幕带断言
   just serve     # 守护进程：http://127.0.0.1:8811/ 是检查器

## 环境

kernel-wait 是 workbench uv 工作区的成员，用共享的环境；依赖变了，在 workbench 根 ``uv sync --all-packages``。kernel 用
守护者的解释器启动，经 ``systemd-run --user --scope``，要 systemd 用户实例在运行（cgroup v2）。只在 Linux（WSL2）上跑过。

## 两个仓库

kernel-wait 有自己的 git 仓库，提交都在这里。外层的 workbench 仓库也跟踪它的文件，作容灾备份。git 跳过嵌入仓库里的新路径：
kernel-wait 新加的文件，外层仓库不会自己跟踪（``git add`` 这个目录会记成一个空的子仓库）。每轮收尾，在 workbench 根把新文件
登记进去再提交；已经跟踪的文件改了，照常提交。

.. code-block:: sh

   git update-index --add -- poc/kernel-wait/<新文件>
