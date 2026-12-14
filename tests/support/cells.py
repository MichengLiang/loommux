"""往真 kernel 交一格，要它跑完。"""

from typing import Any

from hypermorph import ObjectHandle

import loommux


async def ran(kernel: ObjectHandle[Any], source: str, *, within: float = 30, **given: Any) -> loommux.Wakeup:
    """交一格，等它跑完、没有出错，交回那一页；闹钟先响、出了错，当场失败，附上那一页。

    ``loommux.cell`` 因为闹钟响而回来也是正常的返回：只看格子的 ``status`` 就往下走，白等十秒也是绿的（loommux#044）。验闹钟、验出错的
    测试直接用它，自己断言 ``reason``（:ref:`共用的夹具`）。``given`` 原样交给它。
    """

    woke = await loommux.cell(kernel, source, timeout=within, silence=within, **given)
    assert (woke.reason, woke.state["cell"]["status"]) == ("reached", "ok"), f"这一格没有跑完（{woke.reason}）：\n{woke!r}"
    return woke
