"""表格：一格接一格往下写的表格。只有两行表，拼进别的写法里用。

写法取自 AsciiDoc：单独一行 ``|===`` 开，单独一行 ``|===`` 关；行首一个竖线开一格，到下一个格为止。
格的身交给 ``block``，所以它要拼进一种有 ``block`` 这张表的写法；一格里可以放段落、代码块、列表。
哪几格算一行，作者没有写：那是按列数数出来的，读的时候不管。
"""

from quandian.rules import Notation, SpanRule

table_rule = SpanRule(
    extent="paired", opener=r"^\|===$", closer=r"^\|===$", attrs={"kind": "table"}, read_by="cells"
)
tables: Notation = {
    "cells": (
        SpanRule(extent="until_next", opener=r"^\| ?", attrs={"kind": "cell"}, read_by="block"),
    ),
}
