"""记法：一种写法由几张表说清，表里的每一行只说一件事。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SpanRule:
    """表里的一行：什么样的符号开一个圈，这个圈到哪里为止。

    ``opener`` 与 ``closer`` 是正则，按多行模式用：跨行的圈写 ``^…$`` 认整行，行内的圈直接写符号。两种写法进的是同一台机器。
    ``opener`` 里起了名字的组，是作者写在头上的话，原样成为圈的属性；名叫 ``read_by`` 的那一组除外，它说的是身由哪张表来读。
    一张表读的总是某个圈的身：对它来说身的第一个字就是开头，行首的 ``^`` 在那里也成立。

    范围怎么切只有这几种：

    ``paired``
        从 ``opener`` 到 ``closer``。谁开的圈，谁说什么算结束：读它的身的时候只等它自己的 ``closer``，外面要等的一概看不见。
        一直没等到 ``closer``，就到读完为止。``closer`` 里可以写 ``(?P=name)``，意思是“和头上叫这个名字的那一段一样”：
        围栏写了几个减号，就等几个减号。身没人读、``closer`` 又可能出现在身里的括号或字符串里时，写 ``measure_by``。
    ``until_next``
        从 ``opener`` 到同一张表里下一个看得见的 ``until_next`` 的头，或者到读完为止。它没有收尾符。身没人读、
        下一个头又可能出现在身里的字符串或代码块里时，写 ``measure_by``。
    ``per_line``
        从 ``opener`` 起，圈里每换一行，行首都要合 ``continuation``；合不上，圈就到上一行为止。``continuation`` 认走的那一截是这一行的记号：
        里面看不见它，身是遮住记号以后的文字。记号可以是空的，用 ``(?=…)`` 往后看一眼，不占地方：
        看这一行长什么样，或者看过这一行（空行后面还有没有带记号的行）。``continuation`` 里也可以写 ``(?P=name)``：
        缩进多深，由头一行说了算。
    ``unclaimed``
        别的行都不认领的那些行，照 ``per_line`` 来圈。一张表用它兜底；没有这一行的表，没人认领的文字就散着。
        它要写明 ``read_by``：交回原来那张表，这些行会在原地再圈一遍。
    """

    extent: Literal["paired", "until_next", "per_line", "unclaimed"]
    opener: str
    attrs: Mapping[str, str]
    """圈一出现就带着的属性，通常只有 ``kind``。"""
    closer: str = ""
    continuation: str = ""
    """每行的与剩下的：圈里每换一行，行首要合的那条正则。"""
    read_by: str | None = None
    """身交给哪一张表读。不写时交回圈出它的那张表。

    写一个没有登记过的名字，身就没人读、原样留着；惯例写 ``nobody``。作者在头上写了 ``read_by``，以作者写的为准。
    身最后交给了谁，机器记在圈上：有表读过的记 ``read_by``，留着没人读的记 ``left_for``，见 :class:`~quandian.span.Span`。
    """
    measure_by: str | None = None
    """身没人读的时候，靠哪一张表量出它到哪儿为止。成对的与到下一个的才用得上。

    这两种圈的范围要读着身才知道。身交给的名字没有登记时没人读，圈只等自己的 ``closer`` 或下一个头，
    哪怕那是躲在身里的括号、字符串里的一个。写了 ``measure_by``，机器用这张表把身读一遍，只为等到结尾，读出来的圈不留：
    身照旧没人读，圈上照旧记着 ``left_for`` 那个名字，等以后请来的读者（:func:`~quandian.takeover.take_over`）。
    身交给的名字登记了的，读它的那张表顺带就量了，这一栏用不上；每行的与剩下的，范围在读身之前就量好，也用不上。
    """


@dataclass(frozen=True)
class AttachRule:
    """表里的一行：紧贴在圈前面或后面的什么样的文字，算是挂在这个圈上的话。

    ``pattern`` 里起了名字的组成为圈的属性，这段文字归进圈的头（``before``）或尾（``after``）。挂在前面的一组若名叫 ``read_by``，
    说的是这个圈的身由哪张表来读；挂在后面的来得晚，名叫 ``read_by`` 的不算数。
    写在前面却没有紧跟着一个圈的，就只是普通的文字。
    """

    side: Literal["before", "after"]
    pattern: str


type Rule = SpanRule | AttachRule
"""表里的一行：一条圈法，或者一条挂法。"""
type Notation = Mapping[str, Sequence[Rule]]
"""一种写法：表的名字到表。并两个 ``Notation``，就是把两种写法揉在一起。"""
