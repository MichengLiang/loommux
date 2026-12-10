"""例子体：这个项目自己的例子文件的写法。读它的还是同一台机器，整种写法就是下面一张表。

一个用例以 ``¦ 名字 `` 一行开头，下面是原样的输入，到单独一行 ``¦`` 为止；紧跟在后面、到空行为止的那几行是期望的结果，
挂在这个用例上。用例之外的行都是说明文字。``记法：某某`` 一行开一组用例，说明这一组用哪种写法来读；
后面再写 ``，nest`` 或 ``，check``，期望的就是那一步之后的结果。
"""

from quandian.rules import AttachRule, Notation, SpanRule

tables: Notation = {
    "corpus": (
        # constraint: 期望不含最后一行的换行。含了的话，这条后挂在同一个用例后面还能再成立一次，
        #   把下一段说明也挂上来。 @9f923c54
        AttachRule(side="after", pattern=r"\n(?P<expected>.*\S.*(?:\n.*\S.*)*)"),
        SpanRule(
            extent="until_next",
            opener=r"^记法：(?P<notation>[^，\n]+)(?:，(?P<then>.+))?$",
            attrs={"kind": "group"},
        ),
        SpanRule(
            extent="paired",
            opener=r"^¦ (?P<name>.+)$",
            closer=r"^¦$",
            attrs={"kind": "case"},
            read_by="nobody",
        ),
    ),
}
entry = "corpus"
