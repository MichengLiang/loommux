"""标题地址：正文 ``:ref:`` 写一节完全限定名的一个后缀，用 ``::`` 隔开，平时只写标题，有歧义时往上补一级。

名字可以重复，身份必须唯一，地址在使用的那一刻解析成唯一的身份；规矩照 quire 书架 3 号书《容器模型》的《名字》一部，为什么是这个样子，
见 explanation/addressing。

正文的 ``:ref:`` 与 ``:doc:`` 在书帖的图上解析（:mod:`docparts.references`）：名字怎样连上只有书帖那一份。这里留的是在一个文件里选一节的
那几处——``include-section`` 的 ``:target:``、书里取文章一节的 ``include::docparts:``、差距条目的 ``设计``——它们要的是读好的那一节本身，
不是图上的容器；以及 ``:doc:`` 的目标名怎样补，书帖的前端与拼装共用这一份。都是纯函数，节由读的一方给（:mod:`docparts.notation`）。
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

__all__ = ["Heading", "Match", "candidate_lines", "document_name", "in_file", "ref_address", "resolve", "shortest_address", "within"]

_SEPARATOR = "::"


def ref_address(written: str) -> str:
    """``:ref:`` 写下的地址：每个换行连同下一行开头的缩进换成一个空格，其余空白原样（explanation/addressing 的“地址的写法”）。

    书帖的 reST 前端照它交出目标名，拼装照它问图。标题里本来就有的两个空格不折叠：折叠以后，它就与只有一个空格的另一节对上了。
    """
    return re.sub(r"\r?\n[ \t]*", " ", written)


def within(base: str, written: str) -> str | None:
    """相对 ``base`` 目录写下的路径，从仓库根起；跑到仓库外面时为 None。"""
    joined = posixpath.normpath(posixpath.join(base, written))
    return None if joined == ".." or joined.startswith("../") or joined.startswith("/") else joined


def document_name(written: str, directory: str, project: str) -> str:
    """``:doc:`` 写下的文档补成目标名：去掉扩展名的全名，各级用 ``::`` 接起；补不成（跑到仓库外面）时照写下的样子。

    相对写下它的文件所在的目录 ``directory`` 补起，以 ``/`` 开头的从项目目录 ``project`` 的 ``docs/`` 起；两个目录都从仓库根起。

    书帖的 reST 前端照它交出目标名，拼装照它问图：两边补出的名字是同一个，问到的就是图上那条边连着的容器。
    """
    name = written.removesuffix(".rst")
    resolved = within(posixpath.join(project, "docs"), name.lstrip("/")) if name.startswith("/") else within(directory, name)
    return _SEPARATOR.join(PurePosixPath(resolved).parts) if resolved is not None else written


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


@dataclass(frozen=True, slots=True)
class Match:
    """一个候选，连同写下的每一层对上的名字：没写显示文字时，引用显示它们。"""

    heading: Heading
    shown: tuple[str, ...]


def resolve(address: str, headings: Iterable[Heading]) -> list[Match]:
    """一个地址在名表里的全部候选，按名表的顺序。

    地址与一节完全限定名的某个后缀用 ``::`` 接起来以后逐字符相等，这一节就是候选；标题本身含 ``::`` 时不必另设读法，整串比较已经
    把两种读法都算进去了。标题里带 ``/`` 的（《裸 HTTP：/docs 也从描述生成》）照写下的样子整串比，也就对上了。

    :constraint: 只认连续的后缀，不跳过中间的层，不折叠大小写与空白（3 号书《限定不跳过中间的层》《目标名与地址整串相等》）：跳层或折叠以后，
        一个地址能写成的样子成倍增加，中间插了一层的移动也不再让旧引用断开。
    :constraint-test: tests/test_addresses.py::test_an_address_is_a_suffix_of_the_qualified_name
    """
    found: list[Match] = []
    for heading in headings:
        qualified = heading.qualified
        suffix = next((qualified[-count:] for count in range(1, len(qualified) + 1) if _SEPARATOR.join(qualified[-count:]) == address), None)
        if suffix is not None:
            found.append(Match(heading, suffix))
    return found


def in_file(address: str, sections: Iterable[tuple[Heading, Sequence[str]]]) -> list[Match]:
    """在一个文件里选节：``sections`` 是每一节与绑在它上面的显式标签，交回全部候选，按给的顺序。

    标签与标题算出的地址同等对待，逐字符比较：标签与另一节的标题撞上，就是两个候选（explanation/addressing 的“在书帖的图上解析”），
    书帖的图上也是这样。对上标签的候选显示它的标题。
    """
    found: list[Match] = []
    for heading, labels in sections:
        if address in labels:
            found.append(Match(heading, (heading.title,)))
        else:
            found += resolve(address, [heading])
    return found


def shortest_address(target: Heading, headings: Sequence[Heading]) -> str | None:
    """能单独认出 ``target`` 的最短地址：完全限定名里够区分的最短后缀，用 ``::`` 写。

    完全限定名与另一节完全相同时（同一篇里同一个父标题下两节同名），任何后缀都分不开，交回 None：那一节要加标签。
    """
    qualified = target.qualified
    for count in range(1, len(qualified) + 1):
        address = _SEPARATOR.join(qualified[-count:])
        if [match.heading for match in resolve(address, headings)] == [target]:
            return address
    return None


def candidate_lines(matches: Sequence[Match], headings: Sequence[Heading], where: Callable[[Heading], str], *, without_labels: Collection[Heading] = ()) -> list[str]:
    """逐候选给出位置与最短地址；限定词分不开时，先请作者改新写的那一节的名字（容器模型《撞了名，新来的让路》），只能按标题寻址的就只能改名。"""
    lines: list[str] = []
    for match in matches:
        heading = match.heading
        shortest = shortest_address(heading, headings)
        if shortest is not None:
            advice = f"写成「{shortest}」"
        elif heading in without_labels:
            advice = "限定词分不开：书节按标题寻址，改新写的那一节的名字"
        else:
            advice = "完全限定名与另一节完全相同，限定词分不开：改新写的那一节的名字；标题改不了时，给要引用的那一节加标签，引用写标签"
        lines.append(f"  {_SEPARATOR.join(heading.path)}（{where(heading)}）→ {advice}")
    return lines
