"""一个应用发布的投影：写一次领域类，再写哪几种投影各落在哪个文件；写出与核对都认这一份。

几个生成函数只交出文本；这一份说明把文本接到文件上，说明写在应用模块里，命令行
（``python -m hypermorph.clients.projection``）按 ``模块:名字`` 接上它（:ref:`生成物写在哪里、怎样核对`）。
生成物的格式归生成器：比较按字节，不经使用方的格式化器。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from hypermorph.objects.live import LiveObject


@dataclass(frozen=True)
class ProjectionSpec:
    """一个应用发布的投影：领域类与各种投影的去向。

    去向写绝对路径，通常是应用模块旁边的 ``Path(__file__).with_name("client_api.py")``：结果与从哪里运行无关。

    :ivar domains: 应用的领域类，三种投影共用；类名在一份投影里必须唯一。
    :ivar python: Python 具体句柄的模块（:func:`~hypermorph.clients.python_projection`）。
    :ivar typescript: Node 句柄的模块（:func:`~hypermorph.clients.typescript_projection`）。
    :ivar oneshot: 一次性终端的命令树（:func:`~hypermorph.oneshot.spec.oneshot_spec`）。
    :ivar descriptors: 类的描述，页面测试交给假后端开对象（:func:`~hypermorph.clients.projection.descriptors.descriptor_projection`）。
    :raises ValueError: 没有领域类、一个去向都没有、去向不是绝对路径，或两种投影写同一个文件。
    """

    domains: tuple[type[LiveObject], ...]
    python: Path | None = None
    typescript: Path | None = None
    oneshot: Path | None = None
    descriptors: Path | None = None

    def __post_init__(self) -> None:
        destinations = [path for path in (self.python, self.typescript, self.oneshot, self.descriptors) if path is not None]
        if not self.domains:
            raise ValueError("a projection spec needs at least one domain class")
        if not destinations:
            raise ValueError("a projection spec needs at least one of python=, typescript=, oneshot= or descriptors=")
        for path in destinations:
            if not path.is_absolute():
                raise ValueError(f"{path}: write the destination as an absolute path, e.g. Path(__file__).with_name(...), so the result does not depend on where it runs")
        if len(set(destinations)) != len(destinations):
            raise ValueError("two projections of one spec write the same file")

    def files(self) -> dict[Path, str]:
        """每个去向此刻该有的全文；不碰文件。"""

        # 用到哪一种才导入哪一种生成器：只发 Python 句柄的应用不为 Node 与终端的生成器付导入（:ref:`导入：包根是目录`）。
        rendered: dict[Path, str] = {}
        if self.python is not None:
            from .python import python_projection

            rendered[self.python] = python_projection(*self.domains)
        if self.typescript is not None:
            from .typescript import typescript_projection

            rendered[self.typescript] = typescript_projection(*self.domains)
        if self.oneshot is not None:
            from hypermorph.objects.reflection import describe_type
            from hypermorph.oneshot.spec import oneshot_spec

            rendered[self.oneshot] = oneshot_spec(*(describe_type(domain) for domain in self.domains))
        if self.descriptors is not None:
            from .descriptors import descriptor_projection

            rendered[self.descriptors] = descriptor_projection(*self.domains)
        return rendered

    def stale(self) -> list[Path]:
        """不在、或与此刻该有的全文不同的文件；应用的测试断言它为空。

        按字节比较：经文本解码再比，换行符会被悄悄抹平，CRLF 的文件也算对上。
        """

        return _stale(self.files())

    def write(self) -> list[Path]:
        """只写与此刻该有的全文不同的文件，交回写了哪些；对上了的不碰，修改时间不变。"""

        return _write(self.files())


# 命令行一次接几份说明，先合成一张表、查过没有两份写同一个文件，再比较或写出，所以这两步按表做，不按说明做。
def _stale(files: dict[Path, str]) -> list[Path]:
    return [path for path, text in files.items() if not path.is_file() or path.read_bytes() != text.encode("utf-8")]


def _write(files: dict[Path, str]) -> list[Path]:
    changed = _stale(files)
    for path in changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(files[path].encode("utf-8"))
    return changed
