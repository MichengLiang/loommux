"""核对页面注释里写的“docs/…/某篇.rst 的“某节””：那一篇在，那一节也在。

页面工程的注释指向文档时只能写文字：quire 不读 TypeScript，这些引用不在图上，文章搬家或改了标题，由这里报出来。节写标题全文，或标题冒号前的
那一段。``components/live`` 是从 Hypermorph 的 registry 装进来的拷贝，那里的路径指 Hypermorph 自己的文档，由它守着，不查。

``just check`` 每次都跑它，不到一秒。它不是一条 pytest 测试：它读文章，留在那里，改一句正文就要陪跑全部测试（docs/explanation/testing.rst 的
“通过各记各的”）。单独跑：``python scripts/page_comments.py``；对不上的逐条列出，退出码 1。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src/loommux/web"

_HEADING = re.compile(r"^#+ (.+)$", re.M)
_REFERENCE = re.compile(r"(docs/[\w/.-]+\.rst) 的“([^”]+)”")
# 一句引用可能跨行：续行开头的注释记号连同换行去掉再找。折行处的空格随之没了，所以比较标题时不看空白。
_CONTINUED = re.compile(r"\n\s*(?:\*(?!/)|//)\s?")


def references() -> list[tuple[Path, str, str]]:
    """页面注释里的每一处引用：写在哪个文件，指着哪一篇的哪一节。"""
    live = WEB / "src/components/live"
    pages = [path for part in ("src", "e2e") for path in sorted((WEB / part).rglob("*.ts*")) if live not in path.parents]
    return [
        (path, document, section)
        for path in pages
        for document, section in _REFERENCE.findall(_CONTINUED.sub("", path.read_text(encoding="utf-8")))
    ]


def titles(document: str) -> list[str]:
    """一篇文章的全部标题，去掉空白；没有这一篇时是空的。"""
    target = ROOT / document
    return ["".join(title.split()) for title in _HEADING.findall(target.read_text(encoding="utf-8"))] if target.is_file() else []


def stands(document: str, section: str) -> bool:
    """那一篇里有没有这一节。"""
    wanted = "".join(section.split())
    return any(title == wanted or title.startswith(f"{wanted}：") for title in titles(document))


def main() -> int:
    """逐条核对，交回退出码。"""
    found = references()
    if not found:
        print("页面注释里一处指向文档的引用也没找到：页面搬了家，或引用换了写法，这里要跟着改")
        return 1
    broken = [f"  {path.relative_to(ROOT)}：{document} 的“{section}”" for path, document, section in found if not stands(document, section)]
    if broken:
        print("\n".join(["页面注释指着的这几节找不到，文章搬了家或改了标题：", *broken]))
        return 1
    print(f"页面注释里的 {len(found)} 处引用都对得上文档里的一节")
    return 0


if __name__ == "__main__":
    sys.exit(main())
