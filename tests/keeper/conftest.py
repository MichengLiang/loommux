"""守护者这一家（``src/loommux/keeper``）：kernel 对象、一生与它的进程、看板与读数、筛选与回收、在场簿。

量具有两种。验 kernel 对象怎样变，用 ``puppets``：没有进程的一台，就绪、读者交来的事件与退出由测试说出，几毫秒一条。验进程真的起来、真的
收干净，用 ``daemon`` 与 ``idle_kernel``（``keepers``）：真守护者、真 kernel，外部状态从 ``procfs`` 看。看板与在场簿也是活对象，等它们变成某样
用 ``becoming``。
"""
