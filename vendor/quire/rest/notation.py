"""docparts 方言：写成圈点的表，一篇文章读成圈的树，交出每一节的范围、级别与名表条目。

圈只记原文里的四个位置与作者写下的话（圈点的 C1），取一节就是按位置从原文切下一段；读只凭形状与位置，不执行指令，
结果只取决于这一篇的文字。为什么阅读文档这样读、不用 Docutils 读，见 docparts 的 explanation/reading-assembly 的「读：圈点与 docparts 方言」。

表里认的是 docparts 文章实际用到的写法：井号标题、下划线与上下线标题、指令（名字、参数、开头的选项、身）、标签与外部目标、
注释、字段、列表、定义列表、段落；行内的字面量、角色、强调与转义。行内标记照中文的写法认：汉字与全角标点本身就是边界，
不写转义空格（docparts 的 explanation/one-reader 的「方言」）。方言的规矩由例子文件守（tests/examples/dialect.txt）。

写在角色位置上的关系词，读的时候与别的不认识的角色一样，身留给没人；声明在读完以后用上：:func:`declare` 用圈点的接手请读 ``:ref:``
的那张表接手声明过的关系词，交回的圈与 ``:ref:`` 的相同，只多一项关系（explanation/rest-front-end 的“关系的写法”）。
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, replace
from functools import lru_cache

from quandian import AttachRule, ForeignReader, Span, SpanRule, nest, read, take_over
from quandian.rules import Notation

__all__ = [
    "ATX_HEADING",
    "Heading",
    "DIALECT",
    "FULLWIDTH_PUNCTUATION",
    "KNOWN_ROLES",
    "PASSED_ROLES",
    "PY_ROLES",
    "QUIET",
    "RELATION_WORD",
    "Article",
    "Section",
    "declare",
    "dedent_comment",
    "dedent_docstring",
    "explicit_target",
    "keeps_space",
    "opening_fields",
    "read_article",
    "shown",
    "unknown_roles",
]


@dataclass(frozen=True, slots=True)
class Heading:
    """名表里的一节：它的身份（文档名与锚点）、名字（标题）、祖先标题（文章的根标题在最外）、定位用的行号，以及文章所在的地方（``place``：从仓库根起的各级目录名，最后是去掉扩展名的文件名）。"""

    docname: str
    anchor: str
    title: str
    ancestors: tuple[str, ...]
    line: int | None
    place: tuple[str, ...] = ()

    @property
    def path(self) -> tuple[str, ...]:
        """完整的标题路径，从文章的根标题到这一节。"""
        return (*self.ancestors, self.title)

    @property
    def qualified(self) -> tuple[str, ...]:
        """完全限定名：文章所在的目录与文件，接上标题路径。它的每一个后缀都是这一节的地址。"""
        return (*self.place, *self.ancestors, self.title)


#: 第一列井号标题的正则：``hashes`` 是一至六个井号，``title`` 是去掉结尾井号与空白的标题；只有井号、没有标题的行不算，缩进的行也不算
#: （指令身与代码示例里的井号不是标题）。
ATX_HEADING = r"^(?P<hashes>#{1,6})[ \t]+(?P<title>\S[^\n]*?)(?:[ \t]+#+)?[ \t]*$"

# reST 允许的标题装饰符：可打印的 ASCII 标点里 Docutils 推荐的那几个。
_ADORN = r"""[=\-~^"'`#*+_.:]"""
# 指令、字段与定义的身缩进三格；空行后面还跟着缩进的行时，空行也算在里面。
_INDENTED = r"^(?:   |(?=\n+   ))"

# constraint: 选项只在指令身的开头：身从指令那一行末尾的换行起，所以容一个前导换行；整段到第一个空行为止。
#  不锚在开头的话，代码块正文里 ``:代码版本: x`` 这样的行也会被当成选项。 @44fc2979
_OPTIONS = SpanRule(extent="paired", opener=r"\A\n?(?=:[\w-]+:)", closer=r"^$", attrs={"kind": "options"}, read_by="option_lines")
_OPTION = SpanRule(
    extent="paired", opener=r"^:(?P<option>[\w-]+):[ \t]*(?P<value>[^\n]*)", closer=r"$", attrs={"kind": "option"}, read_by="nobody"
)

# 行内标记照中文的写法认（docparts 的 explanation/one-reader 的「方言」）。reST 的标准规则（Inline markup recognition rules）要求标记两侧是空白或
# 某几类标点，汉字算“字”，中文行文于是处处要写转义空格。这里两种标记分开说：
# 字面量与解释文本（角色、引用）两头都写明了定界，紧贴什么都没有歧义，按字符认，``LiveObject``（句柄）这样写就成立；
# 强调的星号会出现在 2**53、*.rst、a*b*c 里，所以开始符前面、结束符后面不能是 ASCII 的字母数字（英文单词之间仍要有边界），
# 汉字与全角标点本身就是边界。旧文本里的转义空格照样读成转义，不显示。
# 星号的两侧：开始符前面不是 ASCII 字母数字、下划线、星号、反引号与反斜杠，结束符后面不是 ASCII 字母数字与下划线。
_WORD_BOUNDS = (r"(?<![A-Za-z0-9_*`\\])", r"(?![A-Za-z0-9_])")


def _inline(kind: str, start: str, end: str, read_by: str | None = None, *, bounds: tuple[str, str] = ("", "")) -> SpanRule:
    """一种成对的行内标记；``bounds`` 是开始符前面、结束符后面要守的边界，不给时按字符认。

    开始符后面要等得到结束符才算数：圈点的成对圈是开了就读到完，这一眼往后看让一个落单的星号或反引号只是一个字，不吞掉后面整段。"""
    before, after = bounds
    closer = rf"(?<=\S){end}{after}"
    return SpanRule(
        extent="paired", opener=rf"{before}{start}(?=\S)(?=[\s\S]*?{closer})", closer=closer, attrs={"kind": kind}, read_by=read_by
    )


_BLOCK: tuple[SpanRule | AttachRule, ...] = (
    SpanRule(
        extent="until_next",
        opener=rf"^(?P<over>{_ADORN})(?P=over)+\n[ \t]*(?P<title>\S[^\n]*?)[ \t]*\n(?P=over)+$",
        attrs={"kind": "heading"},
        read_by="block",
    ),
    SpanRule(
        extent="until_next",
        opener=rf"^(?P<title>\S[^\n]*?)[ \t]*\n(?P<adornment>{_ADORN})(?P=adornment)+[ \t]*$",
        attrs={"kind": "heading"},
        read_by="block",
    ),
    SpanRule(extent="until_next", opener=ATX_HEADING, attrs={"kind": "heading"}, read_by="block"),
    # 代码一类的身只有开头的选项，其余是原文；取内容的指令（auto*、include-section、include）身里只有选项；别的指令身里还是文章。
    SpanRule(
        extent="per_line",
        opener=r"^\.\. (?P<directive>code-block|code|sourcecode|literalinclude|testcode|testoutput|testsetup|testcleanup|doctest|math|raw|csv-table)::[ \t]*(?P<argument>[^\n]*)$",
        continuation=_INDENTED,
        attrs={"kind": "directive"},
        read_by="raw_body",
    ),
    SpanRule(
        extent="per_line",
        opener=r"^\.\. (?P<directive>auto\w+|include-section|include)::[ \t]*(?P<argument>[^\n]*)$",
        continuation=_INDENTED,
        attrs={"kind": "directive"},
        read_by="options",
    ),
    SpanRule(
        extent="per_line",
        opener=r"^\.\. (?P<directive>[\w:-]+)::[ \t]*(?P<argument>[^\n]*)$",
        continuation=_INDENTED,
        attrs={"kind": "directive"},
        read_by="directive_body",
    ),
    # 标签只有名字；名字后面还写了网址的是外部目标，不是标签：把它当成标签，它就会绑到下一节上。
    SpanRule(extent="paired", opener=r"^\.\. _(?P<label>[^:\n]+):(?=[ \t]*$)", closer=r"$", attrs={"kind": "label"}, read_by="nobody"),
    SpanRule(
        extent="per_line",
        opener=r"^\.\. _(?P<target>[^:\n]*):[ \t]+(?P<uri>\S[^\n]*)$",
        continuation=_INDENTED,
        attrs={"kind": "target"},
        read_by="nobody",
    ),
    SpanRule(extent="per_line", opener=r"^\.\.(?: |$)", continuation=_INDENTED, attrs={"kind": "comment"}, read_by="nobody"),
    # 字段体的续行缩进几格都行（Docutils 的语义）：问题记录里有缩进两格的，三格是指令身的规矩。记号最多遮三格：Docutils 按整块
    # 最浅的缩进剥，一行表做不到；遮到三格，缩进三格及更深的身与原来读得一样，更深一层的代码块、列表仍带着自己多出来的缩进。
    SpanRule(
        extent="per_line",
        opener=r"^:(?P<field>[^:\n]+):(?:[ \t]+|$)",
        continuation=r"^(?:[ \t]{1,3}|(?=\n+[ \t]))",
        attrs={"kind": "field"},
        read_by="block",
    ),
    SpanRule(extent="per_line", opener=r"^[-*+] ", continuation=r"^(?:  |(?=\n+  ))", attrs={"kind": "list_item"}, read_by="block"),
    SpanRule(
        extent="per_line", opener=r"^(?:\d+|#)\. ", continuation=_INDENTED, attrs={"kind": "list_item", "ordered": "yes"}, read_by="block"
    ),
    # 词条留在身里，由里面的表读成第一个圈：认不出的编号（``a.``、``1)``）带续行时也落在这一条，词条不读，里面的引用就没人看见。
    SpanRule(
        extent="per_line",
        opener=r"^(?=(?P<term>\S[^\n]*)\n   \S)",
        continuation=_INDENTED,
        attrs={"kind": "definition"},
        read_by="definition_body",
    ),
    SpanRule(extent="unclaimed", opener=r"^(?=.*\S)", continuation=r"^(?=.*\S)", attrs={"kind": "paragraph"}, read_by="inline"),
)

#: docparts 方言：表的名字到表，从 ``block`` 读起。表是圈点的数据，写法见圈点的 ``docs/explanation/path.rst``。
DIALECT: Notation = {
    "block": _BLOCK,
    "options": (_OPTIONS,),
    "option_lines": (_OPTION,),
    "raw_body": (_OPTIONS,),
    "directive_body": (_OPTIONS, *_BLOCK),
    "definition_body": (
        SpanRule(extent="per_line", opener=r"\A(?=\S)", continuation=r"(?!)", attrs={"kind": "term"}, read_by="inline"),
        *_BLOCK,
    ),
    "inline": (
        SpanRule(extent="paired", opener=r"\\", closer=r"(?<=\\[\s\S])", attrs={"kind": "escape"}, read_by="nobody"),
        # 结尾连着三个反引号时，字面量到最后两个为止：双反引号里写一处 ref 角色，角色自己收尾的那个反引号紧挨着字面量的两个，
        #  三个里的第一个归字面量的身。
        _inline("literal", "``", "``(?!`)", read_by="nobody"),
        # 引用交给同名的表，读出尖括号里的目标，圈上记 ``read_by=ref``。别的角色记在 ``role`` 上，身里没人读，原样留着。
        AttachRule(side="before", pattern=r":(?P<read_by>ref):"),
        AttachRule(side="before", pattern=r":(?P<role>[\w:+.-]+):"),
        # 解释文本的结尾可以带一两个下划线：那是超链接引用（`文字 <网址>`_）。
        _inline("interpreted", "`(?!`)", "`(?:__?)?", read_by="nobody"),
        _inline("strong", r"\*\*", r"\*\*", bounds=_WORD_BOUNDS),
        _inline("emphasis", r"\*(?!\*)", r"\*", bounds=_WORD_BOUNDS),
    ),
    # 圈点交给里面那位读者的是从身起往后的全部文字（圈点 C10），所以目标认作"紧跟着收尾反引号的那一对尖括号"，不锚在文字末尾。
    "ref": (SpanRule(extent="paired", opener=r"(?<=\s)<(?=[^<>`]*>`)", closer=r">", attrs={"kind": "target"}, read_by="nobody"),),
}

#: 指向 Python 对象的角色（不带 ``py:`` 前缀的写法；带前缀的同样认）：Sphinx 的 Python 域的全部角色（Sphinx 9.2 的
#: ``PythonDomain.roles``）。名单以 Sphinx 为准，测试与它核对：作者照 Sphinx 的文档写角色，认的该是 Sphinx 认的那几个。
PY_ROLES = frozenset({"attr", "class", "const", "data", "deco", "exc", "func", "meth", "mod", "obj", "type"})
#: 方言照原样放行的排版角色：不是引用，页上原样留着。这张表连同 ``ref`` 与 :data:`PY_ROLES`，就是方言认得的全部角色；再加上
#: 仓库声明过的关系词，表外的角色文章检查报出来，写错的引用由此查得到（explanation/rest-front-end 的“关系的写法”）。只列文章正文里真写着的：
#: 2026-12-02 数过用 docparts 的 14 个项目，正文里不是引用的角色只有 ``:math:``、``:sup:``（kiteline 写 2 的 53 次方）与 ``:download:``
#: （``:python:``、``:pyobject:``、``:file:`` 这些都写在字面量或代码块里，不是角色）。多列一个没人用的，写错成它的引用就漏报了。
PASSED_ROLES = frozenset({"math", "sup", "download"})
#: 一个关系词的写法：字母、数字（任何文字）与连字符。它要写在角色的位置上，也要原样成为图里的谓词。
RELATION_WORD = re.compile(r"[\w-]+")
#: 方言自己认得的角色：读成引用的 ``ref``，与不读成引用、各有去处的 Python 角色和排版角色。别的角色是不是引用，看仓库的声明。
KNOWN_ROLES = frozenset({"ref"}) | PY_ROLES | PASSED_ROLES
#: 不占正文位置的圈：标题的记号、注释、标签与外部目标。开头的字段表前面与字段之间可以夹着它们（:func:`opening_fields`）。
QUIET = frozenset({"marker", "comment", "label", "target"})


@dataclass(frozen=True)
class Section:
    """一篇文章里的一节。

    :ivar heading: 名表里的样子，交给 docparts 的 ``addresses.resolve``；``anchor`` 是标题在原文里的字符位置。
    :ivar span: 认亲以后的圈：从标题到最后一个下级的末尾，按位置切原文就是这一节。
    :ivar level: 深浅，最外一层是 1。
    :ivar labels: 绑在这一节上的显式标签：标题前面紧挨着的那几个，与 Docutils 的 ``PropagateTargets`` 一样。
    :ivar labels_start: 第一个显式标签在原文里的位置；没有标签时为 None。
    """

    heading: Heading
    span: Span
    level: int
    labels: tuple[str, ...]
    labels_start: int | None = None


@dataclass(frozen=True)
class Article:
    """读好的一篇：原文与认亲以后的树。"""

    text: str
    tree: Span

    def sections(self, docname: str, place: tuple[str, ...] = ()) -> list[Section]:
        """每一节，按文档顺序；``docname`` 与 ``place``（文章从仓库根起的目录与文件，见 :class:`Heading`）只进名表条目，不影响读。"""
        found: list[Section] = []
        pending: list[tuple[str, int]] = []

        # 标签与标题都只在节这一层：标签绑到紧跟着的那个元素，中间隔着注释不算隔开。认亲以后，上一节末尾的标签与下一节的标题
        # 可能在不同的层，所以按文档顺序走、用一张共享的待绑清单。
        def walk(parent: Span, ancestors: tuple[str, ...]) -> None:
            for child in parent.children:
                kind = child.attrs.get("kind")
                if kind == "label":
                    pending.append((child.attrs["label"].strip(), child.start))
                elif kind == "heading":
                    title = shown(child.attrs["title"], read(child.attrs["title"], DIALECT, "inline"))
                    heading = Heading(docname, str(child.start), title, ancestors, self.line(child.start), place)
                    found.append(
                        Section(
                            heading, child, len(ancestors) + 1, tuple(label for label, _ in pending), pending[0][1] if pending else None
                        )
                    )
                    pending.clear()
                    walk(child, (*ancestors, title))
                elif kind not in {"comment", "marker"}:
                    pending.clear()

        walk(self.tree, ())
        return found

    def line(self, position: int) -> int:
        """原文里一个字符位置在第几行，从 1 数。"""
        return self.text.count("\n", 0, position) + 1


@lru_cache(maxsize=512)
def read_article(text: str) -> Article:
    """读一篇文章：照方言读成圈，推出标题的深浅，再认亲。

    井号标题的深浅就是井号的个数：写在行首，读一行就知道。下划线与上下线标题说不出个数，在它们自己之间按样式在这一篇里第一次出现的
    先后推，先出现的浅（Docutils 的规矩）；它们是旧写法，照样认，不与井号标题比先后。结果只取决于文字，同一份输入只读一次。
    """
    raw = read(text, DIALECT, "block")
    order: dict[tuple[str, str], int] = {}
    for span in _spans(raw):
        if span.attrs.get("kind") == "heading" and "hashes" not in span.attrs:
            order.setdefault(_style(span), len(order) + 1)
    return Article(text, nest(raw, lambda span: _depth(span, order)))


def declare(article: Article, words: Collection[str]) -> Article:
    """用上声明过的关系词：角色名是其中一个词、身还没人读的圈，请读 ``:ref:`` 的那张表接手，挂上 ``read_by=ref`` 与 ``relation``。

    读的时候不知道声明，``:depends-on:`乙::丙``` 只是一个身留给没人的角色圈（``left_for`` 是 ``nobody``）。声明写在别的文件里，在读完以后
    用上（《容器模型》的《声明在读完以后用上》）：这里是圈点的接手，交回一棵新树，原来那棵不动。接过的圈与 ``:ref:`` 的圈相同，只多一项
    ``relation``，下游照 ``:ref:`` 处理。只取这一篇里真写着的词，同一份输入只接一次。
    """
    present = frozenset(words) & _roles(article.tree)
    if not present:
        return article
    return _declared(article.text, present)


def unknown_roles(article: Article) -> frozenset[str]:
    """这一篇里写着、方言自己不认得的角色（不论带不带 ``py:``）：它们是不是引用，看仓库的声明（:data:`KNOWN_ROLES`）。"""
    return frozenset(role for role in _roles(article.tree) if role.removeprefix("py:") not in KNOWN_ROLES)


@lru_cache(maxsize=512)
def _declared(text: str, words: frozenset[str]) -> Article:
    article = read_article(text)
    readers = [ForeignReader({"kind": "interpreted", "role": word, "left_for": "nobody"}, _read_target) for word in sorted(words)]
    return Article(text, _as_ref(take_over(text, article.tree, readers), words))


def _read_target(visible: str) -> list[Span]:
    # constraint: ref 表认的目标是“紧跟着收尾反引号的那一对尖括号”：读的时候里面那位读者看得到身后面的字（圈点 C10）。接手只交给它
    #  身里的字，补上收尾的反引号，它看到的就是读时那一截；同一张表，不另写一份只认身的。 @4b169a06
    return read(visible + "`", DIALECT, "ref").children


def _as_ref(span: Span, words: frozenset[str]) -> Span:
    children = [_as_ref(child, words) for child in span.children]
    attrs = span.attrs
    # 接过的圈改记 read_by（圈点 take_over 的规矩，名字仍是 nobody）；没接过的仍记着 left_for。
    if attrs.get("kind") == "interpreted" and attrs.get("role") in words and "read_by" in attrs:
        return replace(span, attrs={"kind": "interpreted", "read_by": "ref", "relation": attrs["role"]}, children=children)
    return replace(span, children=children)


def _roles(span: Span) -> frozenset[str]:
    return frozenset(each.attrs["role"] for each in _spans(span) if each.attrs.get("kind") == "interpreted" and "role" in each.attrs)


def shown(text: str, span: Span) -> str:
    """``span`` 的身去掉行内记号以后显示出来的字，与 Docutils 的 ``astext()`` 一致。

    字面量与没人读的角色显示身里的原文；写了显示文字的引用（``文字 <目标>``）只显示文字；转义显示被转义的那个字，转义的空白不显示。
    """
    pieces: list[str] = []
    cursor = span.body_start
    for child in span.children:
        pieces.append(text[cursor : child.start])
        pieces.append(_shown_child(text, child))
        cursor = child.end
    pieces.append(text[cursor : span.body_end])
    return "".join(pieces)


def _shown_child(text: str, child: Span) -> str:
    match child.attrs.get("kind"):
        case "marker" | "target":
            return ""
        case "escape":
            escaped = text[child.body_start : child.body_end]
            return "" if escaped.isspace() else escaped
        case "interpreted" if any(grand.attrs.get("kind") == "target" for grand in child.children):
            return shown(text, child).rstrip()
        case "literal" | "interpreted":
            return text[child.body_start : child.body_end]
        case _:
            return shown(text, child)


def _depth(span: Span, order: dict[tuple[str, str], int]) -> int | None:
    if span.attrs.get("kind") != "heading":
        return None
    if "hashes" in span.attrs:
        return len(span.attrs["hashes"])
    return order[_style(span)]


def _style(span: Span) -> tuple[str, str]:
    attrs = span.attrs
    if "over" in attrs:
        return ("over", attrs["over"])
    return ("under", attrs["adornment"])


def _spans(span: Span) -> Iterator[Span]:
    yield span
    for child in span.children:
        yield from _spans(child)


def opening_fields(spans: Iterable[Span]) -> Iterator[Span]:
    """开头的字段表：从头起连着的字段圈。不占正文位置的圈（:data:`QUIET`）在前面与字段之间都不算隔开，第一个别的圈结束它。

    一节开头的字段表是这一节的属性，文件第一个标题之前的是文件的；前端交出的属性与快照读出的头字段都照这一份认。
    """
    for span in spans:
        kind = span.attrs.get("kind")
        if kind in QUIET:
            continue
        if kind != "field":
            return
        yield span


def explicit_target(span: Span, text: str) -> tuple[int, int, int] | None:
    """一处角色写成 ``显示文字 <目标>`` 时，交回（显示文字的起点，目标的起点，目标的终点）；没写尖括号时为 None。

    ``:ref:`` 的目标由表读成一个圈（``target``）；别的角色身里没人读，尖括号照 Sphinx 的写法从身的末尾认。
    """
    target = next((child for child in span.children if child.attrs.get("kind") == "target"), None)
    if target is not None:
        return span.body_start, target.body_start, target.body_end
    body = text[span.body_start : span.body_end].rstrip()
    if not body.endswith(">") or "<" not in body:
        return None
    opening = span.body_start + body.rindex("<")
    return span.body_start, opening + 1, span.body_start + len(body) - 1


def dedent_docstring(text: str) -> tuple[str, Callable[[int], int]]:
    """照 :func:`inspect.cleandoc` 去掉 docstring 第一行开头的空白与第二行起的公共缩进；交回去掉以后的文字，与把其中的偏移换回原值里的偏移的函数。

    方言按缩进认块，缩进不去掉，第二行起整段会被读成引文。只去缩进，不展开制表符、不删首尾的空行：每一行在原值里的位置只差去掉的
    那几个字，偏移换得回去；Python 前端再把原值里的偏移换成文件里的。
    """
    return _dedent(text, first_apart=True)


def dedent_comment(text: str) -> tuple[str, Callable[[int], int]]:
    """去掉一块注释各行公共的缩进；交回与 :func:`dedent_docstring` 相同。

    Python 前端交来的一块注释是每行 ``#`` 之后的原字符，``#`` 后面的空格与续行的缩进都还在。各行一样对待：第一行不像 docstring
    那样紧跟在引号后面，它的缩进与别的行是同一种东西。
    """
    return _dedent(text, first_apart=False)


def _dedent(text: str, *, first_apart: bool) -> tuple[str, Callable[[int], int]]:
    # first_apart 时第一行的空白整个去掉，不算进公共缩进（cleandoc 的做法）；否则每行都算进公共缩进。只有空白的行不算。
    lines = text.splitlines(keepends=True)
    margin = min((len(line) - len(line.lstrip(" \t")) for line in lines[1 if first_apart else 0 :] if line.strip()), default=0)
    starts: list[int] = []
    origins: list[int] = []
    pieces: list[str] = []
    cleaned = original = 0
    for index, line in enumerate(lines):
        indent = len(line) - len(line.lstrip(" \t"))
        removed = indent if first_apart and index == 0 else min(margin, indent)
        starts.append(cleaned)
        origins.append(original + removed)
        pieces.append(line[removed:])
        cleaned += len(line) - removed
        original += len(line)

    def back(position: int) -> int:
        index = max(bisect.bisect_right(starts, position) - 1, 0)
        return origins[index] + position - starts[index]

    return "".join(pieces), back


#: 全角标点：自带空白，两边不留空格。省略号与破折号在中英文里都用，另一边是西文时照西文的习惯，不在这里。
FULLWIDTH_PUNCTUATION = frozenset("，。、；：！？（）「」『』【】《》〈〉“”‘’")


def keeps_space(left: str, right: str) -> bool:
    """两个字之间的一个空格该不该在：一侧是 ASCII 字母或数字、另一侧不是全角标点，才该在。

    空格只照语言的规矩（docparts 的 explanation/one-reader 的「方言」）：中文与西文之间留间隙，汉字与汉字之间不留，全角标点自带空白、两边不留。
    生成文字的地方（地图接注释的续行与行号）照这一条去留，作者手写的照同一条写。
    """
    if left in FULLWIDTH_PUNCTUATION or right in FULLWIDTH_PUNCTUATION:
        return False
    return any(char.isascii() and char.isalnum() for char in (left, right))
