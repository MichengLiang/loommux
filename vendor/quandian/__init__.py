"""圈点：把照约定写的文字读成 S 表达式，从这里起程序指得出、改得动它。

文件里只有一串字，程序能问的只有第几个字是什么。作者照约定写字，结构藏在形状与位置里，读的人靠约定在心里补。
想对文字做任何事，查、改、拒绝、换成别的表示，先得指得出“这一个”。所以先有一步，读：形状与位置照规则得出结构，
藏在位置里的信息（范围、先后、包含）写成显式的，把作者省掉的括号补回来；查、改、换成别的表示，都在读出来的东西上做。
古人读书，在字句旁加圈加点，把段落和要紧处标出来；名字是从这里来的。

对象是凡照约定写的字：Markdown、reST、AsciiDoc、Org 这一类文章的写法（同行叫 descriptive markup），
剧本、验收场景、记账这些小语言，程序里写下来的边界也在内。规则写成几张表，一行只说一种边界；读它的程序只需要认得三样：

* 圈：原文里连续的一段，分成头、身、尾（:class:`~quandian.span.Span`）；
* 挂：作者写在符号里的话，成了挂在圈上的属性；
* 交给谁：圈的身由哪一张表接着读。交出去的那一段，外面就看不见了。

哪些符号开一个圈、怎样算结束、身交给谁，全写在表里（:mod:`quandian.rules`）。读的机器
（:func:`~quandian.reader.read`）不认识任何一种语言：换一张表就是另一种语言，并两张表就是两种语言揉在一起。

读出来的只有范围、作者写下的话，和每个圈的身交给了谁；读的时候从不拒绝。谁包着谁是读的时候就定下的；
谁是谁的上级是从这些推出来的（:func:`~quandian.infer.nest`），别的关系同样记在属性与位置上、读完以后去认；
位置是原文上的地址，照地址写下来的关系也是 S 表达式。
写得合不合规矩是更后面的事（:func:`~quandian.lint.check`）。

圈的身交给一个名字、而这个名字没有登记成表时，身原样留着，圈上记一条 ``left_for``；之后可以请不在表里的读者来接
（:func:`~quandian.takeover.take_over`）。这样的身到哪儿为止，表里可以另写一句靠哪张表来量（:class:`~quandian.rules.SpanRule` 的 ``measure_by``）。

读出来的东西在内存里是圈，写下来是 S 表达式，两样是同一样东西（:func:`~quandian.printer.to_sexp` 写）：
给人看的省掉位置，写给程序的一样不省，用 :func:`~quandian.sexp.from_sexp` 读回来就是原来那棵树。
S 表达式自己也是一种写法，整种写法是 :mod:`quandian.sexp` 里的三行表。
"""

from quandian.infer import nest
from quandian.lint import Check, check
from quandian.printer import to_sexp
from quandian.reader import read
from quandian.rules import AttachRule, SpanRule
from quandian.sexp import from_sexp
from quandian.span import Span
from quandian.takeover import ForeignReader, take_over

__all__ = [
    "AttachRule",
    "Check",
    "ForeignReader",
    "Span",
    "SpanRule",
    "check",
    "from_sexp",
    "nest",
    "read",
    "take_over",
    "to_sexp",
]
