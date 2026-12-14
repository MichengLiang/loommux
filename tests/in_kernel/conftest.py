"""kernel 里这一家（``src/loommux/in_kernel``）：使用者写格子时碰得到的，与替它记录、收尾的那些扩展。

``prelude/`` 的 heredoc、``watches``、``Outputs``、``Kernels``，格子头在这里化掉，看一眼不留痕迹，中断与回执，这一生的历史，环境的话。

多半要真 kernel 才看得见，量具是 ``idle_kernel``：用 ``cells.ran`` 交一格、要它跑完；要一格或一个监视“还没结束”，用 ``gate``，不睡；等记录线程写下
输出，用 ``histories.recorded``。只是改写源码或文字的（heredoc、格子头、``_``）直接调那个函数，几毫秒一条。
"""
