"""守护者各对象的公开拒绝。任何一端的客户端按类型接住它们，不为此导入守护者。"""

from __future__ import annotations


class NameTakenError(ValueError):
    """这个名字已经有一个对象在用。"""


class SlashInNameError(ValueError):
    """名字里有 ``/``：``/`` 只由组生出来（``a/build`` 是在 a 下面开 build），名字自己不能带。"""


class NoParentError(ValueError):
    """要放进的组不在：没有这个名字的 kernel，或它正在回收。"""


class TimelessPolicyError(ValueError):
    """要存成自动回收的筛选没有时间：每个 kernel 一申请就合上它，存下来就是一开就收。"""


class AwayUndeclaredError(ValueError):
    """筛选对没声明的一组写了离开多久：那一组从没有人声明过在场，没有离开的时刻。"""


class NotAKernelError(ValueError):
    """要声明在场的不是此刻开着的 kernel：没有这个名字，它是守护者、看板或在场簿，或它正在回收。"""


class OperatedSinceError(ValueError):
    """回收时带上的 ``seen`` 已经不是这个 kernel 的最后操作：调用的一方看到以后，又有人操作过它。"""
