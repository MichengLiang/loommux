"""kernel 里生来就有的 ``Out``：读这一生每一格的输出。

作为 IPython 扩展加载（``--ext loommux.in_kernel.prelude.outputs``），排在记录器后面。它站在记录器交出的只读入口
（:func:`loommux.in_kernel.history.reader`）上，只管怎样显示、怎样当一个映射用；为什么是这个样子，见 :ref:`在 kernel 里读这一生的输出`。

``Out`` 原是 IPython 给值缓存 ``_oh`` 起的别名，没有一处按这个名字找它；开机时换成这里的对象，值缓存照旧在 ``_oh`` 与 ``_n``。
记录器没有加载成时不换，报出为什么。
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from loommux.contract import delivery, segments
from loommux.in_kernel import history

if TYPE_CHECKING:
    from IPython.core.interactiveshell import InteractiveShell
    from IPython.utils.capture import RichOutput

    from loommux.in_kernel.history import Reader


class Shown(str):
    r"""一格看得见的输出：作为一格最后的表达式时照原文显示，不带引号、不把换行写成 ``\n``。

    它是一份输出，不是一个值：带引号的显示是给值看的。放进列表、字典里时照 ``repr`` 写，几份排在一起才分得出边界。切片、搜索、
    比较、当 ``str`` 传参都照常，``repr()`` 仍是标准的字面量。
    """

    def _repr_pretty_(self, printer: Any, cycle: bool) -> None:  # noqa: ANN401 - IPython 的 printer 不导出类型，协议只要求它有 text() 与 stack
        # printer.stack 是正在画的对象一层一层的 id（IPython.lib.pretty 的 RepresentationPrinter.pretty 每进一层压一个）：只有自己时是最顶层。
        if len(printer.stack) > 1:
            printer.text(repr(self))
            return
        # displayhook 在 text/plain 后面自己补一个换行，一格的输出又多以换行结束：去掉末尾那一个，显示出来与那一格一字不差。
        printer.text(self.removesuffix("\n"))


class Outputs(Mapping[int, Shown]):
    """这一生每一格的输出，命名空间里叫 ``Out``：``Out[3]`` 是第 3 格看得见的全部输出（打印的、展示的、表达式的结果、回溯），一个字符串；``Out.raw(3)`` 是原样的一串分段，图在里面。值在 ``_3``。

    ::

        Out[12].splitlines()[-40:]                                   # 最后 40 行
        [line for line in Out[12].splitlines() if "FAILED" in line]  # 找一个词
        Out.raw(12)[3]                                               # 作为最后一个表达式：那张图再显示一次

    它是一个映射，格子号到那一格的输出：``n in Out``、``len(Out)``、``for n in Out``、``Out.get(n)`` 照常，列的是这一生进过历史的格子。

    醒来那一页说输出太长、换成了提示语时，就这样读；读出来的照样按交付的规矩交到眼前，要整段就在读它的那一眼（或那一格）
    第一行写 ``%%loommux --full-output``。

    看得见的字与醒来那一页同一条规则：图处是它的 ``text/plain`` 占位符，转义与控制字符丢掉，回车之后再写的字盖掉这一行
    原来的（进度条只留最后一版）。正在跑的那一格也读得到，是它此刻攒下的；主壳与看一眼里都能读。只有这一生的格子：一眼
    与监视不进历史，它们的输出在等它们的那一页上。
    """

    def __init__(self, reader: Reader) -> None:
        self._reader = reader

    def __getitem__(self, number: int) -> Shown:
        return Shown(delivery.visible(segments.terminal(self._parts(number))))

    def __iter__(self) -> Iterator[int]:
        return iter(self.numbers())

    def __len__(self) -> int:
        return len(self.numbers())

    def __contains__(self, number: object) -> bool:
        # 只看号在不在，不为此去读那一格的输出；True 不当成第 1 格，同 __getitem__。
        return isinstance(number, int) and not isinstance(number, bool) and number in self.numbers()

    def raw(self, number: int) -> list[str | RichOutput]:
        """``In[number]`` 那一格原样的一串分段，照先后：字是 ``str``，带着程序写的转义码；图是 IPython 的 ``RichOutput``，带着展示交来的 bundle（``.data``），会显示自己：一眼里把它作为最后一个表达式，那张图就再显示一次。

        整格照先后再放一遍::

            for p in Out.raw(12):
                print(p, end="") if isinstance(p, str) else p.display()

        :raises KeyError: 这一生没有这一格进过历史（一眼、还没开始执行、属于上一生）。
        :raises TimeoutError: 记录线程 5 秒没有回音。
        """
        from IPython.utils.capture import RichOutput

        return [piece if isinstance(piece, str) else RichOutput(piece["data"], {}) for piece in self._parts(number)]

    def _parts(self, number: int) -> list[segments.Segment]:
        # bool 是 int 的子类；Out[True] 多半是写错了，不当成第 1 格。
        if isinstance(number, bool) or not isinstance(number, int):
            raise TypeError(f"格子号是一个 int，收到 {type(number).__name__}")
        return self._reader.parts(number)

    def numbers(self) -> list[int]:
        """这一生进了历史、此刻读得到的格子号，从小到大。"""
        return self._reader.numbers()

    def __repr__(self) -> str:
        numbers = self.numbers()
        have = "还没有格子" if not numbers else f"有 {len(numbers)} 格：Out[{numbers[0]}] 到 Out[{numbers[-1]}]"
        return (
            f"Out：这一生每一格的输出，{have}。\n"
            "Out[n] 是第 n 格看得见的全部输出（图处是占位符），Out.raw(n) 是原样的一串分段（字带转义码，图是 RichOutput）；"
            "值在 _n；切片、搜索用 Python。"
        )


def load_ipython_extension(shell: InteractiveShell) -> None:
    # %who 不列它：它属于 kernel，不是使用者的东西。IPython 的 Out 只是值缓存 _oh 的别名（init_user_ns），displayhook、
    # %reset -f out 与 %history -o 都经 _oh 与 output_hist，不按名字找它：换走这个别名，IPython 自己照常（:ref:`在 kernel 里读这一生的输出`）。
    shell.push({"Out": Outputs(history.reader())}, interactive=False)
