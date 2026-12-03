"""交付：一格的输出交到读的人眼前的那一下，看得见的字在 8,192 个 token 以内就整段给，超了换成一段提示语。

上界加在交付上，不加在产出上：kernel 对象与这一生的历史存的都是原文，守护者与记录器不判上界；只有醒来的那一页
（``observer.page.Wakeup`` 的显示）在交出去时照这里的规则（:ref:`交付：产出原样，交到读的人眼前那一次有上界`）。
看得见的字的规则也是 ``Outputs[n]`` 的规则，所以写在这里一处。
"""

from __future__ import annotations

import re
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tiktoken

# 词表与上界与 loommux 相同（projects/loommux 的 execution/record.py）：同一个 Agent 在两边读到的那一页按同一种 token 计。
ENCODING = "o200k_base"
LIMIT = 8_192

# 输出是终端的原料，带着程序写的转义码；交给读的人的是看得见的字。记号与回车的规则与检查器画终端输出的那一份相同
# （Hypermorph registry/live/ansi.tsx 的 TOKEN 与 parseAnsi）：两处看到的是同一段字。依次是完整的 CSI；以 BEL 或 ST
# 结束的 OSC 与同属字符串类的 DCS、SOS、PM、APC；ESC 加中间字节再加结束字节；换行；单独的回车；末尾没到齐的半截
# 转义；其余的控制字符（制表符与换行除外）。
_TOKEN = re.compile(
    r"(\x1b\[[0-?]*[ -/]*[@-~])"
    r"|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[ -/]*[0-OQ-WYZ\\`-~]"
    r"|(\r?\n)"
    r"|(\r)"
    r"|\x1b(?:\[[0-?]*[ -/]*|[\]PX^_][^\x07\x1b]*\x1b?|[ -/]*)\Z"
    r"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"
)


def visible(text: str) -> str:
    """终端输出剥成看得见的字：转义与控制字符丢掉；回车之后再写字就盖掉这一行原来的（进度条一遍遍重写同一行）。"""

    lines: list[str] = []
    line = ""
    overwrite = False
    last = 0

    def write(chunk: str) -> None:
        nonlocal line, overwrite
        if chunk == "":
            return
        if overwrite:
            line, overwrite = "", False
        line += chunk

    for match in _TOKEN.finditer(text):
        write(text[last : match.start()])
        last = match.end()
        if match.group(2) is not None:
            lines.append(line)
            line, overwrite = "", False
        elif match.group(3) is not None:
            overwrite = True
    write(text[last:])
    lines.append(line)
    return "\n".join(lines)


@cache
def _encoding() -> tiktoken.Encoding:
    # 用到时才取：词表第一次加载要读文件，导入本模块（kernel 里读 Outputs 也导入它）不必为此付钱。
    import tiktoken

    return tiktoken.get_encoding(ENCODING)


def tokens(text: str) -> int:
    """一段字有多少个 ``o200k_base`` token；按普通文字数，``<|endoftext|>`` 这样的写法不当特殊记号。"""

    return len(_encoding().encode_ordinary(text))


def deliver(raw: str, *, full_output: bool) -> tuple[str, bool]:
    """一段输出交出去的样子：看得见的字，以及它能不能整段交出（说了要全文，或在上界以内）。"""

    text = visible(raw)
    return text, full_output or tokens(text) <= LIMIT


def _summary(text: str, pictures: int) -> str:
    lines = len(text.splitlines())
    images = f"，{pictures:,} 张图" if pictures else ""
    return f"输出已省略：{lines:,} 行，{len(text):,} 字，{_size(len(text.encode()))}{images}；超过 {LIMIT:,} token 的上限。"


def _size(count: int) -> str:
    # 写法照 loommux 的 _format_binary_size（mcp/presentation.py）。
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    value = float(count)
    unit = 0
    while value >= 1024 and unit < len(units) - 1:
        value /= 1024
        unit += 1
    if unit == 0:
        return f"{count:,} B"
    return f"{f'{value:.2f}'.rstrip('0').rstrip('.')} {units[unit]}"


def _both(pictures: int) -> str:
    return "（连字带图）" if pictures else ""


def omitted_cell(text: str, number: int | None, pictures: int = 0) -> str:
    """一格的输出超了上界时交出的提示语；``text`` 是看得见的字，``number`` 是它的格子号，``pictures`` 是它有几张图。

    整格换成提示语，图也在被换掉的那一格里（:ref:`交付：一格整段去留`）；有图时指向取回它们的地方。按读的人此刻的处境分路，
    每条路一个现成的动作；提示语出现时那一格已经跑完，主壳空着，路都走交一格（:ref:`交付：产出原样，交到读的人眼前那一次有上界`）。
    """

    if number is None:
        # 没有格子号的一格没开始执行过，不在这一生的历史里；原文只在槽位上。
        lines = [_summary(text, pictures), "这一格不在这一生的历史里：原文在 kernel 对象的 output 上（Wakeup.output），下一格会覆盖它。"]
        if pictures:
            lines.append("图在 kernel 对象的 output 上（Wakeup.parts），照先后与字排在一起。")
        lines.append(f"如果事先就知道要完整读{_both(pictures)}：交格子时第一行写 %%loommux --full-output。")
        return "\n".join(lines)
    read = f"Outputs[{number}]"
    lines = [
        _summary(text, pictures),
        f"原文都在 {read} 里，不用重跑这一格。",
        f"如果这一次就要完整读：交一格，第一行写 %%loommux --full-output，下面 print({read})。",
    ]
    if pictures:
        lines.append(f"图在 Outputs.raw({number}) 里，照先后与字排在一起；在一格里把要看的那一张作为最后一个表达式，它就再显示一次。")
    lines += [
        f"如果不确定要不要全读：先交一格用 Python 找位置，例如 {read}.splitlines()[-40:]、"
        f'[l for l in {read}.splitlines() if "Error" in l]，再读需要的那一段。',
        f"如果事先就知道要完整读{_both(pictures)}：交格子时第一行写 %%loommux --full-output。",
    ]
    return "\n".join(lines)


def omitted_glance(text: str, pictures: int = 0) -> str:
    """一眼的输出超了上界时交出的提示语。一眼是查询，再看一眼没有代价，要完整读就再看一眼。"""

    return "\n".join(
        (
            _summary(text, pictures),
            f"如果要完整读{_both(pictures)}：再看一眼，第一行写 %%loommux --full-output。",
            "如果不确定要不要全读：在这一眼的代码里只取需要的那一段，切片、搜索用 Python。",
        )
    )


def omitted_watch(text: str, name: str, pictures: int = 0) -> str:
    """一个监视的输出超了上界时交出的提示语；原文在 ``watches[name].output()``。

    路走看一眼：再交一格，结束的监视就退场，退场以后它的原文读不到了（:ref:`kernel 对象只放此刻`）。"""

    read = f'await watches["{name}"].output()'
    return "\n".join(
        (
            _summary(text, pictures),
            f"原文都在 {read} 里，不用重新登记。",
            "再交一格它就退场、读不到了，所以读它走看一眼；结局也在登记它的人手里（start 交回的 Watch 的 result）。",
            f"如果这一次就要完整读：看一眼，第一行写 %%loommux --full-output，下面 print({read})"
            + ("（图处是占位符）。" if pictures else "。"),
            f"如果不确定要不要全读：先在看一眼里用 Python 找位置，例如 ({read}).splitlines()[-40:]，再读需要的那一段。",
            f'如果事先就知道要完整读{_both(pictures)}：登记时写 watches.start("{name}", …, full_output=True)。',
        )
    )
