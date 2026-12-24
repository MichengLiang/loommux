"""写出各扇门读的生成物，或核对它们与源码一致（``--check``）。

它们要的静态事实只在源码改动时变，所以在这里一次写成。领域类的投影写在下面的 ``PROJECTION``（Hypermorph 的
``ProjectionSpec``），写出与核对都认它，按字节比较。它写在这个开发脚本里，不写进包：包里多一个导入这四个类的模块，分层合同就要为
一件只在开发时做的事另开一层。

命令行是一次调用一个进程的信使，看帮助、挂命令树时不导入守护者与观察者（:ref:`命令行：每一样公共能力一条命令`），它读两份：

* ``oneshot.json``：``Daemon``、``Board``、``Presence``、``Kernel`` 四个类的一次性终端投影；
* ``help.json``：说明的正文（:ref:`说明：一份正文，各扇门各自读`）：程序、``cell``、``look``、``wait``、``serve`` 与 ``init`` 的帮助是包与同名函数的
  docstring 整段，原文原样，字段在内：交进去的格子在 IPython 里，``:param`` 说的句柄、``until``、``on`` 是读的人在格子里写的东西
  （:ref:`进了格子就是 IPython`）。终端自己的那几句在 ``cli.py``，不进这里。它摘的是 docstring，不是领域类的投影，所以由这里自己写。

页面工程读两份，是页面与守护者之间的契约（docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）：

* ``web/src/biz/objects.generated.ts``：四个类起了名字的类型与各自的 ``<类名>State``，页面读的状态形状从这里导入，不再手抄；
* ``web/e2e/descriptors.generated.json``：四个类的描述，页面的浏览器测试交给假后端（Hypermorph 的 ``@hypermorph/world``）开对象。

改了领域类或这几个 docstring 以后跑 ``just generated``；``tests/cli/test_cli.py`` 核对文件与这里写出的逐字节相同。
"""

from __future__ import annotations

import argparse
import inspect
import json
from pathlib import Path

from hypermorph.clients.projection import ProjectionSpec

import loommux
from loommux import serving
from loommux.contract import config
from loommux.keeper.daemon_object import Daemon
from loommux.keeper.housekeeping.board import Board
from loommux.keeper.housekeeping.presence import Presence
from loommux.keeper.kernel_object.kernel import Kernel
from loommux.observer import waiting

PACKAGE = Path(__file__).resolve().parents[1] / "src/loommux"
WEB = PACKAGE / "web"
PROJECTION = ProjectionSpec(
    (Daemon, Board, Presence, Kernel),
    oneshot=PACKAGE / "oneshot.json",
    typescript=WEB / "src/biz/objects.generated.ts",
    descriptors=WEB / "e2e/descriptors.generated.json",
)
HELP = PACKAGE / "help.json"


def help_text() -> str:
    """``help.json`` 的全文。"""

    words = {
        "loommux": inspect.getdoc(loommux),
        "cell": inspect.getdoc(waiting.cell),
        "look": inspect.getdoc(waiting.look),
        "wait": inspect.getdoc(waiting.wait),
        "serve": inspect.getdoc(serving.serve),
        "init": inspect.getdoc(config.init),
    }
    # 与 oneshot_spec 同一种序列化：同样的源码写出逐字节相同的文本。
    return json.dumps(words, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    options = argparse.ArgumentParser(description="写出各扇门读的生成物，或核对它们与源码一致。")
    options.add_argument("--check", action="store_true", help="只核对，不写；不一致时以 1 退出")
    check = options.parse_args().check
    text = help_text().encode("utf-8")
    if check:
        stale = [path.name for path in PROJECTION.stale()]
        if not HELP.is_file() or HELP.read_bytes() != text:
            stale.append(HELP.name)
    else:
        stale = []
        PROJECTION.write()
        HELP.write_bytes(text)
    if stale:
        raise SystemExit(f"生成物与源码不一致：{', '.join(stale)}；跑 just generated")


if __name__ == "__main__":
    main()
