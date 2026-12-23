"""kernel 的入口：守护者按路径运行它，拉起每一生；``loommux`` 从此出自这个文件所在的那一份。

命令是 ``python <守护者留下的那一份>/loommux/in_kernel/launch.py``。它不是扩展，是装扩展的：开机加载哪几样，清单（:data:`EXTENSIONS`）与模块住在同一份里，守护者不知道有哪几样。

那一份既不留在 ``sys.path`` 上，也不进环境变量：kernel 派生的进程照旧读它们自己环境里的 loommux。见
:ref:`kernel 用哪一份代码：与守护者同一份，换新的要说一声`。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 照先后加载。加载仍由 IPython 做（--ext）：一样加载出错，它报出来，接着加载下一样。
EXTENSIONS = (
    # 第一个加载：后面几个扩展说的话与崩溃都经它的管道汇进守护者的日志。
    "loommux.in_kernel.logs",
    # 紧跟着改回 ipykernel 为 notebook 前端写的颜色：要早于守夜人派生进程、早于开机文件（那里有意设的照旧作数）。
    "loommux.in_kernel.environment",
    "loommux.in_kernel.wakeup",
    "loommux.in_kernel.underscore",
    "loommux.in_kernel.quiet",
    "loommux.in_kernel.figures",
    # 中断落在开头的钩子里也结束这一格。包在 figures 已经包好的 events.trigger 外面：别的事件与线程经它交给 figures。
    "loommux.in_kernel.interrupt",
    # 每个执行请求都有回执：处理函数冲出中断或异常、回执还没发时补一份，读者才认得这一格结束了。
    "loommux.in_kernel.reply",
    # obj? 的说明打印出来，不写成 page payload：读的一方只读 IOPub。
    "loommux.in_kernel.pager",
    "loommux.in_kernel.history",
    # 守护者来不及收尾就消失时，这一生自己收掉。
    "loommux.in_kernel.lifeline",
    # 格子头在输入转换时化掉，正文就是这一格本身。
    "loommux.in_kernel.header",
    # 交来的是源码，不是粘贴的会话记录：IPython 的提示符剥离会改写 cell magic 的正文与字符串里的 doctest。
    "loommux.in_kernel.verbatim",
    # 环境的话发出之前补上说话的地方：越过上界时凭它指出是谁。
    "loommux.in_kernel.sideband",
    # 生来就有的能力，一样一行（:ref:`生来就有的能力：prelude`）；排在水电后面：它们站在接好的 kernel 上。
    "loommux.in_kernel.prelude.watches",
    "loommux.in_kernel.prelude.outputs",
    # 连回守护者、管别的 kernel；号与地址在环境里。
    "loommux.in_kernel.prelude.kernels",
    "loommux.in_kernel.prelude.heredoc",
)


def _take_this_copy() -> None:
    """让 ``loommux`` 出自这个文件所在的那一份：先导入包根，子模块此后沿它的 ``__path__`` 找，路径随即撤掉。"""

    here = Path(__file__).resolve()
    # Python 把脚本所在的目录放在最前面，那里的 logs、header、history 会盖住别人的同名模块。
    if sys.path and Path(sys.path[0]).resolve() == here.parent:
        del sys.path[0]
    root = str(here.parents[2])
    sys.path.insert(0, root)
    import loommux as loommux

    sys.path.remove(root)


def main() -> None:
    _take_this_copy()
    from ipykernel.kernelapp import launch_new_instance

    launch_new_instance([*sys.argv[1:], *(part for name in EXTENSIONS for part in ("--ext", name))])


if __name__ == "__main__":
    main()
