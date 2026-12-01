"""写出命令行随包的两份生成物，或核对它们与源码一致（``--check``）。

命令行是一次调用一个进程的信使，看帮助、挂命令树时不导入守护者与观察者（:ref:`命令行：每一样公共能力一条命令`）。它要的
静态事实只在源码改动时变，所以在这里一次写成：

* ``oneshot.json``：``Daemon``、``Board``、``Presence``、``Kernel`` 四个类的一次性终端投影（Hypermorph 的 ``oneshot_spec``）；
* ``help.json``：说明的正文（:ref:`说明：一份正文，各扇门各自读`）：手写命令的帮助是同名函数 docstring 的摘要与解释，由
  ``hypermorph.explain`` 切开（:param、:returns、:raises 说的是 Python 的参数、返回与异常，终端有 NAME、选项与退出码；切法与对象命令的
  终端帮助同一份），原文原样；``serve`` 与程序的帮助是函数与 ``kernel_wait`` 包的 docstring 整段（没有字段）。终端自己的那几句在
  ``cli.py``，不进这里。

改了领域类或这几个 docstring 以后跑 ``just terminal``；``tests/test_cli.py`` 核对文件与这里写出的逐字节相同。
"""

from __future__ import annotations

import argparse
import inspect
import json
from collections.abc import Callable
from pathlib import Path

import hypermorph
from hypermorph.objects.reflection import describe_type
from hypermorph.oneshot.spec import oneshot_spec

import kernel_wait
from kernel_wait import serving
from kernel_wait.keeper.board import Board
from kernel_wait.keeper.daemon_object import Daemon
from kernel_wait.keeper.kernel import Kernel
from kernel_wait.keeper.presence import Presence
from kernel_wait.observer import waiting

PACKAGE = Path(__file__).resolve().parents[1] / "src/kernel_wait"


def _body(function: Callable[..., object]) -> str:
    """一个手写命令在终端读到的正文：摘要与解释的原文，字段切走。"""

    explained = hypermorph.explain(inspect.getdoc(function), frozenset(inspect.signature(function).parameters))
    return "\n\n".join(text for text in (explained.summary, explained.explanation) if text)


def rendered() -> dict[str, str]:
    """两份生成物的全文，按文件名。"""

    words = {
        "kernel-wait": inspect.getdoc(kernel_wait),
        "cell": _body(waiting.cell),
        "look": _body(waiting.look),
        "wait": _body(waiting.wait),
        "serve": inspect.getdoc(serving.serve),
    }
    return {
        "oneshot.json": oneshot_spec(describe_type(Daemon), describe_type(Board), describe_type(Presence), describe_type(Kernel)),
        # 与 oneshot_spec 同一种序列化：同样的源码写出逐字节相同的文本。
        "help.json": json.dumps(words, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    }


def main() -> None:
    options = argparse.ArgumentParser(description="写出命令行随包的两份生成物，或核对它们与源码一致。")
    options.add_argument("--check", action="store_true", help="只核对，不写；不一致时以 1 退出")
    check = options.parse_args().check
    stale = []
    for name, text in rendered().items():
        path = PACKAGE / name
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(name)
        else:
            path.write_text(text, encoding="utf-8")
    if stale:
        raise SystemExit(f"生成物与源码不一致：{', '.join(stale)}；跑 just terminal")


if __name__ == "__main__":
    main()
