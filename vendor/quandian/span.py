"""圈：原文里连续的一段，和挂在它上面的属性。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Span:
    """原文里连续的一段，分成头、身、尾三截。

    四个位置都是原文里的偏移，数的是 Unicode 码位，也就是 Python ``str`` 的下标；先后是
    ``start ≤ body_start ≤ body_end ≤ end``：

    * 头 ``[start, body_start)``：认出这个圈的那些符号，连同挂在它前面的话；
    * 身 ``[body_start, body_end)``：圈住的内容，交给谁读的就是这一截；
    * 尾 ``[body_end, end)``：收尾的符号，连同挂在它后面的话。没等到收尾就读完了的圈，尾是空的。

    圈自己只带这四个数。头、身、尾的文字不另存，拿位置去切原文就是。
    别的语言的字符串下标不一定是码位（JavaScript 数的是 UTF-16 的码元），拿这四个数去切原文之前，先换成自己的下标；
    为什么取码位，见 ``docs/explanation/design.rst`` 的“一个圈四个数”。

    读出来的圈，属性有三样：表里说它一出现就带着的那几条，``kind`` 也只是其中一条；作者写在头尾上的话；
    和机器记下的一条，身交给了谁。那个名字登记成了表、身由它读过，记 ``read_by``；没有登记、身原样留着，记 ``left_for``。
    两条的值都是那个名字，一个圈上恰有其中一条；遮住的记号（类是 ``marker`` 的小圈）没有身，不记。
    作者在头上写的那一句 ``read_by`` 说的是身由哪张表来读，它不另存，结局就是这两条之一。
    孩子是身里面圈出来的更小的圈，按原文的先后排着，彼此不相交；孩子之间没被圈住的文字就散在那里，不是节点。
    """

    start: int
    body_start: int
    body_end: int
    end: int
    attrs: dict[str, str]
    children: list[Span]

    def head(self, text: str) -> str:
        """认出这个圈的那一截原文。"""
        return text[self.start : self.body_start]

    def body(self, text: str) -> str:
        """圈住的那一截原文。"""
        return text[self.body_start : self.body_end]

    def tail(self, text: str) -> str:
        """收尾的那一截原文；没等到收尾时是空的。"""
        return text[self.body_end : self.end]
