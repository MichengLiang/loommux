"""给命令陈述领域事实的装饰器。

一条信息是否写进领域对象，用一个问题判断：换一块屏幕，换成手表或者换成
模型，这条信息还成立吗？“收获撤不回来”在每块屏幕上都成立，属于领域事实；
“收获按钮是红色”只在某一套主题里成立，留在界面一侧（见
:ref:`语义词汇只陈述领域事实`）。

这里的装饰器沿用 ``typing.final`` 与 ``warnings.deprecated`` 的写法：只在函数上
留下一项事实，不包装函数、不改变调用。反射读取它，写进对象描述，界面与模型
从描述取得。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .descriptors import GuardDescriptor

IRREVERSIBLE_ATTRIBUTE = "__hypermorph_irreversible__"
MODIFIES_ATTRIBUTE = "__hypermorph_modifies__"
GUARD_ATTRIBUTE = "__hypermorph_guards__"
COLD_ATTRIBUTE = "__hypermorph_cold__"


def irreversible[T: Callable[..., object]](method: T) -> T:
    """陈述这条命令的效果撤不回来。

    这是一项陈述，Runtime 无法也不应要求调用方先确认：它承诺“这件事撤不回来”，
    不承诺会出现确认框。界面据此在执行前请人确认，模型据此在调用前停下来想一想；
    主题把它映射到 ``destructive`` 这类语义令牌。

    :param method: 领域类上的公开方法。
    :returns: 原函数本身，只多了一项可被反射读取的标记。
    """

    setattr(method, IRREVERSIBLE_ATTRIBUTE, True)
    return method


def modifies[T: Callable[..., object]](*fields: str) -> Callable[[T], T]:
    """陈述这条命令只改动这些公开字段。

    “调整目标湿度只改目标湿度”在每块屏幕上都成立，是领域事实；它让界面把命令
    画在它改动的字段旁边，让模型知道做完以后去看哪一项（见
    :ref:`语义词汇只陈述领域事实`）。陈述了就由 Runtime 检查：物化之后、检查字段
    注解之前，本次改变的顶层字段必须都在声明里，否则按
    :class:`~hypermorph.objects.public_values.PublicValueError`（``execution``）回滚。
    来源与消息经私有入口进入，没有命令描述，不受这项检查。

    字段以名字给出，与 ``OptionsFrom("slots")`` 相同：类体里 ``mode`` 这个名字指的是
    它的默认值，而不是字段本身。不给任何名字，陈述的是这条命令不改任何公开字段。
    这样的只读命令也不发送消息；Runtime 让它与其他只读事务共享对象锁、同时执行
    （见 :ref:`只读事务与写事务`），发了消息就按执行失败回滚。

    :param fields: 同一类上的公开状态字段名。
    :returns: 标记命令的装饰器；被装饰的方法原样返回。
    :raises TypeError: 给出的不是字段名字符串时抛出；名字是否对应公开字段，在描述
        类时检查。
    """

    stray = [field for field in fields if not isinstance(field, str) or not field]
    if stray:
        raise TypeError(f"modifies takes state field names, got {stray!r}")
    names = tuple(dict.fromkeys(fields))

    def mark(method: T) -> T:
        setattr(method, MODIFIES_ATTRIBUTE, names)
        return method

    return mark


def guard[T: Callable[..., str | None]](*commands: Callable[..., object]) -> Callable[[T], T]:
    """把一个私有方法声明为这些命令的可用性守卫。

    守卫回答“现在能说这句话吗”：它只读取公开状态，返回 ``None`` 表示命令此刻
    可以执行，返回一句话表示此刻不能执行以及原因。同一条规则有三处用途
    （见 :ref:`守卫：一条规则，三处使用`）：

    * Runtime 每次提交后计算全部守卫，不能执行的命令与原因随同一版本的
      :class:`~hypermorph.state.Snapshot` 交付为 ``unavailable``，界面据此把按钮
      变灰，模型据此在调用前知道结果；
    * 命令在对象锁内、进入方法之前按已提交的不可用表拒绝，交付
      :class:`~hypermorph.runtime.lifecycle.CommandUnavailableError`，方法体因此不再重复
      这项判断；
    * 守卫抛出异常或返回其他值属于物化失败，事务回滚。

    守卫接收命令方法本身而不是名字，改名时编辑器与类型检查器一并跟上；因此它
    写在所守命令的定义之后。守卫必须是私有的同步方法、只接收 ``self``：公开
    方法会成为命令，异步方法无法在物化时求值。同一命令挂有多个守卫时，按
    声明顺序取第一句原因。

    :param commands: 同一类上的公开命令方法。
    :returns: 标记守卫的装饰器；被装饰的方法原样返回。
    :raises TypeError: 没有给出命令，或给出的不是方法时抛出。
    """

    if not commands:
        raise TypeError("guard needs at least one command, e.g. @guard(pause)")
    names: list[str] = []
    for command in commands:
        name = getattr(command, "__name__", None)
        if isinstance(command, str) or not callable(command) or not isinstance(name, str):
            raise TypeError(f"guard takes the command methods themselves, got {command!r}")
        names.append(name)

    def mark(method: T) -> T:
        setattr(method, GUARD_ATTRIBUTE, (*getattr(method, GUARD_ATTRIBUTE, ()), *names))
        return method

    return mark


def cold[T: Callable[[Any], bool]](method: T) -> T:
    """把一个私有方法声明为这个对象“此刻算不算冷”的判断。

    它只读取公开状态，返回 ``True`` 表示这个对象此刻冷了：琴房已经收回、计划已经收尾。冷不冷是
    领域的判断；此刻有没有人在看、有没有来源接着，是 Runtime 的事实。两者都成立，存储才把它请出
    内存（见 :ref:`常驻与冷`）。它不按“最近用没用过”判断：领域知道的是状态。

    与 :func:`guard` 一样是私有的同步方法、只接收 ``self``：公开方法会成为命令，异步方法无法在
    物化时求值。“此刻算不算冷”只有一个答案，一个类最多一个。这些在描述类时检查，不成立时报
    ``TypeError``。

    :param method: 领域类上的私有方法。
    :returns: 原函数本身，只多了一项可被反射读取的标记。
    """

    setattr(method, COLD_ATTRIBUTE, True)
    return method


def unavailable_commands(instance: object, guards: Sequence[GuardDescriptor]) -> dict[str, str]:
    """按声明顺序计算全部守卫，返回此刻不能执行的命令与原因。

    每次提交都计算全部守卫，而不是只算可能影响结果的那几个：守卫抛出的异常
    因此不取决于其他守卫此刻的结论，同一份状态总是得出同一结果。

    :param instance: 守卫所属的领域对象。
    :param guards: 描述中按声明顺序排列的守卫。
    :returns: 命令名到原因的表；全部可用时为空表。
    :raises TypeError: 守卫返回的既不是 ``None`` 也不是非空字符串时抛出。
    """

    table: dict[str, str] = {}
    for item in guards:
        reason = getattr(instance, item.method)()
        if reason is None:
            continue
        if not isinstance(reason, str) or not reason.strip():
            raise TypeError(f"guard {item.method} must return None or a non-empty reason, got {reason!r}")
        for command in item.commands:
            table.setdefault(command, reason)
    return table


def is_cold(instance: object, method: str | None) -> bool:
    """求这个对象“此刻算不算冷”的判断；类没有 :func:`cold` 时为 ``False``。

    与 :func:`unavailable_commands` 在同一个时刻求值：打开时在初始状态上，之后每次提交物化时在
    新状态上，结果随 Snapshot 发布（见 :ref:`常驻与冷`）。

    :param instance: 判断所属的领域对象。
    :param method: 描述里的 ``cold_method``；``None`` 表示类没有声明。
    :raises TypeError: 判断返回的不是 ``bool``：``None`` 或一个原因字符串读起来都像“冷了”，会被悄悄当真。
    """

    if method is None:
        return False
    answer = getattr(instance, method)()
    if not isinstance(answer, bool):
        raise TypeError(f"@cold judgement {method} must return a bool, got {answer!r}")
    return answer
