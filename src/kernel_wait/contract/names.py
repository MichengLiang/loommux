"""守护者、kernel 与命令行共用的几个名字：四个环境变量与三个固定的对象身份。

守护者拉起每一生时把这一生的名字与自己的地址写进它的环境（:ref:`kernel 里的 Kernels：每一生知道自己是谁、守护者在哪`），
环境变量随这一生派生的进程继承下去，kernel 里起的命令行读的是同一份；守护者打开三个固定的对象，命令行按它们挑对象。
日志管道的 fd 号与级别也经环境交给每一生（:doc:`/explanation/logs`），kernel 开机读完就从环境里拿掉：那根管道只属于 kernel 进程。
它们单住一个只有常量的模块：命令行是一次调用一个进程的信使，导入闭包就是每次调用的启动成本，``in_kernel/kernels.py`` 带着
``asyncio``，``keeper/application.py`` 带着 Hypermorph 与 jupyter_client。
"""

NAME_VARIABLE = "KERNEL_WAIT_NAME"
URL_VARIABLE = "KERNEL_WAIT_URL"
LOG_FD_VARIABLE = "KERNEL_WAIT_LOG_FD"
LOG_LEVEL_VARIABLE = "KERNEL_WAIT_LOG_LEVEL"
DAEMON_ID = "daemon"
BOARD_ID = "board"
PRESENCE_ID = "presence"
