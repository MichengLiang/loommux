"""向操作系统要的几样：Linux 的原文与各平台的译本；守护者与 kernel 里的代码经它碰操作系统。

只认操作系统：不认 Jupyter 的库、Hypermorph 与 ``contract``，不写日志，日志由调用的一方记。``platforms.keeper`` 给守护者进程，
``platforms.in_kernel`` 给 kernel 进程，各写接口、各问一次平台；每个平台一个子包。
"""

# 守夜人的进程号写在这一生目录里的这个文件：kernel 那一侧起它时写，守护者就绪时读，道别时照它放过守夜人（:ref:`收掉以前先道别`）。两侧互不认识，
# 所以放在两侧都取得到的地方。
WARDEN_FILE = "warden"
