"""骨架：Python 那种写法里，不用懂式子就读得出的那一层。整种写法就是下面四张表。

登记了的：带 block 的语句（Python 文档叫复合语句，行首的 ``if``、``for``、``def``、``class`` 这些词开头），连同它的头；
三种括号；四种引号的字符串和里面的转义；注释；``lambda`` 到它自己的冒号。
块到下一行缩进不比它深的代码为止，中间的空行与只有注释的行不算数。式子里谁先算、写得合不合 Python 的规矩，不在这一层。
"""

from quandian.lint import Check
from quandian.rules import Notation, SpanRule

escape_rule = SpanRule(
    extent="paired",
    opener=r"\\",
    closer=r"(?<=\\[\s\S])",
    attrs={"kind": "escape"},
    read_by="nobody",
)

# 这几种圈护着自己的里面：里面的冒号、行首的词、缩进，外面都看不见。
guards = (
    # 三个引号的写在一个引号的前面：同一处两样都成立时，按表里的先后。
    SpanRule(
        extent="paired", opener=r'"""', closer=r'"""', attrs={"kind": "string"}, read_by="in_string"
    ),
    SpanRule(
        extent="paired", opener=r"'''", closer=r"'''", attrs={"kind": "string"}, read_by="in_string"
    ),
    SpanRule(
        extent="paired", opener=r'"', closer=r'"', attrs={"kind": "string"}, read_by="in_string"
    ),
    SpanRule(
        extent="paired", opener=r"'", closer=r"'", attrs={"kind": "string"}, read_by="in_string"
    ),
    SpanRule(
        extent="paired", opener=r"#", closer=r"$", attrs={"kind": "comment"}, read_by="nobody"
    ),
    SpanRule(
        extent="paired", opener=r"\(", closer=r"\)", attrs={"kind": "bracket"}, read_by="expr"
    ),
    SpanRule(
        extent="paired", opener=r"\[", closer=r"\]", attrs={"kind": "bracket"}, read_by="expr"
    ),
    SpanRule(
        extent="paired", opener=r"\{", closer=r"\}", attrs={"kind": "bracket"}, read_by="expr"
    ),
)

# lambda 自己带着一个冒号：从这个词到那个冒号是它的参数表，圈起来，语句的头就看不见这个冒号。
lambda_rule = SpanRule(
    extent="paired",
    opener=r"\blambda\b",
    closer=r":",
    attrs={"kind": "lambda_header"},
    read_by="expr",
)

# 语句的头：从身的第一个字起（\A 只在这位读者手里那段字的开头成立），到看得见的第一个冒号。
# 冒号后面紧跟着等号的是 :=，不算。
header_rule = SpanRule(
    extent="paired", opener=r"\A", closer=r":(?!=)", attrs={"kind": "header"}, read_by="expr"
)

# match 与 case 也能当变量名，认得细一点：match 往后看到下一行是不是缩进的 case；
# case 后面要跟空格，再跟一个不像赋值、取属性、收括号的字。
_KEYWORDS = (
    r"(?:async[ \t]+)?(?:def|for|with)|if|elif|else|while|try|except|finally|class"
    r"|match(?=[^\n]*:[ \t]*(?:#[^\n]*)?\n[ \t]+case\b)"
    r"|case(?=[ \t]+[^\s=,.:)\]}])"
)

# constraint: 块用成对的切法，不用每行。括号开着的时候版面不算数，续行可以不比 def 缩得深；
#   每行的范围是先量的，看不见那一行躲在括号里。成对的读着身等收尾，括号里的行它本来就看不见。
#   头把自己的缩进记成 ``indent``（顶格的语句这一回没认上，收尾里那一段就是空的）；
#   收尾不占地方，是下一行缩进不比 ``indent`` 深的代码（空行与只有注释的行不算）。 @5a7e8f0d
compound_statement_rule = SpanRule(
    extent="paired",
    opener=rf"^(?P<indent>[ \t]+)?(?P<keyword>{_KEYWORDS})\b",
    closer=r"^(?!(?P=indent)[ \t])(?=[ \t]*[^\s#])",
    attrs={"kind": "compound_statement"},
    read_by="in_statement",
)

tables: Notation = {
    "statements": (compound_statement_rule, *guards),
    "in_statement": (header_rule, compound_statement_rule, *guards),
    "expr": (*guards, lambda_rule),
    "in_string": (escape_rule,),
}
entry = "statements"

checks = (
    Check(
        "这一句的头没有等到冒号", {"kind": "header"}, lambda span, parent: span.body_end == span.end
    ),
)
