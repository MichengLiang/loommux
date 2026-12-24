"""守护者这一家（``src/loommux/keeper``），照源码分三组。

``kernel_object/`` 是一台 kernel 此刻的状态、命令与它的几本账；``housekeeping/`` 是看板与读数、筛选与回收、在场簿；``life/`` 是一生的进程怎样起、怎样收，
与它用的代码。几组合起来才看得见的留在这里：一组 kernel、托管、两头的日志。

量具有两种。验 kernel 对象怎样变，用 ``puppets``：没有进程的一台，就绪、读者交来的事件与退出由测试说出，几毫秒一条。验进程真的起来、真的
收干净，用 ``daemon`` 与 ``idle_kernel``（``keepers``）：真守护者、真 kernel，外部状态从 ``procfs`` 看。看板与在场簿也是活对象，等它们变成某样
用 ``becoming``。
"""
