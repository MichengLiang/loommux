"""守护者各对象的公开拒绝。任何一端的客户端按类型接住它们，不为此导入守护者。

守卫的拒收经 Hypermorph 交到调用方时只剩一句话（``CommandUnavailableError.reason``），所以交一格、看一眼被拒的那几句话连同
它们的代码只写在这里：守卫照代码说话（:func:`refusal`），接住拒收的地方照同一份模板认回代码（:func:`refused`），记进日志的
``reason``（:ref:`日志：发生过什么，写给看守的人与复盘的人`）。经 HTTP 到了别的进程，拿到的那句话照样认得回来。
"""

from __future__ import annotations

import re

_SAID = {
    # 还没有人交时它就挂在命令上：只说此刻怎样，不说“你交的没有执行”，工具的名字放在后面（:ref:`主壳还被占着：两处都说下一步`）。
    # 页面对人另有说法（:ref:`界面上的名字`），它照 kernel 的状态换，不认这里的字。
    "busy": "{busy_with} 还没跑完，跑完才能交下一格：用 wait 等它，或用 look 看一眼",
    "glance_busy": "正在看 {busy_with}，等它看完再看",
    "starting": "kernel 还在启动",
    "restarting": "kernel 正在重启",
    "stopping": "kernel 正在回收",
    "dead": "kernel 的进程已经退出：restart 或 recycle",
    "failed": "kernel 没能启动：restart 或 recycle",
}
_HEARD = [(code, re.compile(re.escape(said).replace(re.escape("{busy_with}"), r"(?P<busy_with>.+?)"))) for code, said in _SAID.items()]


def refusal(code: str, **details: str) -> str:
    """守卫说的那句话：``code`` 是 ``busy``、``glance_busy``、``starting``、``restarting``、``stopping``、``dead``、``failed`` 之一。"""

    return _SAID[code].format(**details)


def refused(reason: str) -> dict[str, str]:
    """从守卫说的那句话认回代码与细节（``reason``，忙着时另有 ``busy_with``）；不是这里的模板说的，就是空的。"""

    for code, heard in _HEARD:
        if match := heard.fullmatch(reason):
            return {"reason": code, **match.groupdict()}
    return {}


class NoParentError(ValueError):
    """要放进的组不在：没有这个号的 kernel，或它正在回收。"""


class NoDirectoryError(ValueError):
    """申请时写的工作目录不存在，或不是目录。"""


class TimelessPolicyError(ValueError):
    """要存成自动回收的筛选没有时间：每个 kernel 一申请就合上它，存下来就是一开就收。"""


class AwayUndeclaredError(ValueError):
    """筛选对没声明的一组写了离开多久：那一组从没有人声明过在场，没有离开的时刻。"""


class KeeperLeavingError(ValueError):
    """申请时守护者正在退出：申请到的 kernel 不会有人拉起。等新的守护者起来再申请。"""


class KeeperOutdatedError(ValueError):
    """要换上此刻盘上的 kernel 代码，可它与守护者照同一份说话的约定已经变了：两边得一起换，要重启守护者。"""


class BrokenCodeError(ValueError):
    """要换上的 kernel 代码不成语法，或试开一台没有起来；没有换，原来的那一份照常用。"""


class NotAKernelError(ValueError):
    """要声明在场的不是此刻开着的 kernel：没有这个号，它是守护者、看板或在场簿，或它正在回收。"""


class LetterTooLongError(ValueError):
    """这封信，连同寄信的人已经寄去、对方还没读到的，一页装不下。信没有寄出，先前寄到的照旧在。"""


class OperatedSinceError(ValueError):
    """回收时带上的 ``seen`` 已经不是这个 kernel 的最后操作：调用的一方看到以后，又有人操作过它。"""
