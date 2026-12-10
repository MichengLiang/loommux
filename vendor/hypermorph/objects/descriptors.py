"""Python 对象的字段、参数和命令描述。描述值由反射生成，客户端和协议投影读取它们。

类型以两种形式交付：类型提示供人阅读和生成句柄，JSON Schema 供界面与模型
取得值的完整形状（取值集合、范围、记录字段）。同一对象的 schema 共享一组
``$defs``，记录类型只定义一次。

描述按类缓存，同一个描述值被 Runtime、客户端与生成器共同持有，因此只读：
schema 虽以普通字典存放，持有者不修改它们；需要加工时使用
:func:`hypermorph.protocol.codec.descriptor_to_dict` 取得独立副本。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from hypermorph.state.patch import Appends

from .fields import UNSET, Kept, Resident


@dataclass(frozen=True, slots=True)
class FieldDescriptor:
    """一个公开状态字段的反射描述。

    :ivar name: Python 类中声明的字段名。
    :ivar type_hint: 去除 ``Annotated`` 外壳后的类型提示。
    :ivar default: 类体给出的初始值；没有默认值时由内部 sentinel 表示。
    :ivar description: 供对象描述和客户端显示的简短说明。
    :ivar update_mode: 字段的常见更新形状。
    :ivar metadata: ``Annotated`` 中保留的全部元数据。
    :ivar value_schema: 对象交出的字段值的 JSON Schema（序列化形状），
        包含 ``Annotated`` 中声明的约束。
    :ivar kept: 字段声明的生命周期（见 :class:`~hypermorph.objects.fields.Kept`）；``None``
        表示只活在这一次打开里。写在 ``type`` 别名里与写在字段上读得一样，外面一层优先。
    :ivar resident: 内存里只留最后几条（见 :class:`~hypermorph.objects.fields.Resident`）；
        ``None`` 表示整个值都在内存里。
    :ivar appends: 值里声明了追加的位置，字段一级的声明是根上的那一处，Runtime 推导更新时照它走（见
        :ref:`普通 Python 与 self.state`）；没有任何追加声明时为 ``None``。它是从类型建出来的推导用的索引，不上线：
        嵌套的声明随 ``value_schema`` 交给读者，字段一级的是 ``update_mode``。
    """

    name: str
    type_hint: object
    default: object = UNSET
    description: str | None = None
    update_mode: str = "replace"
    metadata: tuple[object, ...] = ()
    value_schema: dict[str, Any] | None = None
    kept: Kept | None = None
    resident: Resident | None = None
    # 不参与比较：同一个类描述两次各建一棵，它们说的是同一件事。
    appends: Appends | None = field(default=None, compare=False)

    @property
    def has_default(self) -> bool:
        """说明类体是否提供了默认值。"""

        return self.default is not UNSET


@dataclass(frozen=True, slots=True)
class ParameterDescriptor:
    """一个公开命令参数的反射描述。

    :ivar name: 参数名。
    :ivar type_hint: 去除 ``Annotated`` 外壳后的类型提示。
    :ivar kind: Python 参数种类的小写名称。
    :ivar default: 参数默认值；必填参数使用内部 sentinel 表示。
    :ivar description: 参数元数据或 reST ``:param name:`` 字段中的说明。
    :ivar metadata: ``Annotated`` 中保留的全部元数据。
    :ivar value_schema: 调用方可以交来的值的 JSON Schema（验证形状）。可变
        参数描述单个元素。
    :ivar options_from: ``OptionsFrom`` 指向的状态字段名；参数只能取该字段的
        键或成员，取值集合由当前状态给出。
    """

    name: str
    type_hint: object
    kind: str
    default: object = UNSET
    description: str | None = None
    metadata: tuple[object, ...] = ()
    value_schema: dict[str, Any] | None = None
    options_from: str | None = None

    @property
    def has_default(self) -> bool:
        """说明调用方是否可以省略此参数。"""

        return self.default is not UNSET

    @property
    def required(self) -> bool:
        """按名字给值时这个参数必须给出：没有默认值，又不是可变参数（可变参数不给就是空的）。

        这条规则只写在这里；线上描述带着它的结果，页面照读（:ref:`裸 HTTP：/docs 也从描述生成`）。
        """

        return not self.has_default and self.kind not in {"var_positional", "var_keyword"}


@dataclass(frozen=True, slots=True)
class CommandDescriptor:
    """一个公开方法的命令描述。

    :ivar name: Python 方法名，也是客户端命令名。
    :ivar parameters: 按函数签名顺序排列的参数描述。
    :ivar return_type: 方法返回类型提示。
    :ivar return_metadata: 返回注解 ``Annotated`` 中的元数据。生成返回值的 schema 与解析返回值读同一份，
        约束、标记在返回值上与在参数上效果相同。
    :ivar description: 方法 docstring 的首个非空行。
    :ivar docstring: 完整说明，供句柄 help 与调用判断使用。
    :ivar explanation: 说明里摘要之后、字段以外的原文（:mod:`hypermorph.objects.docstrings`）；参数各有一格的读者
        （终端的选项、页面的输入框）读它，不再从全文里剥。
    :ivar returns: 说明里 ``:returns:`` 的原文。
    :ivar raises: 说明里 ``:raises 异常名:`` 一条一项。
    :ivar return_schema: 命令返回值的 JSON Schema（序列化形状）。
    :ivar irreversible: 命令的效果撤不回来（见
        :func:`~hypermorph.objects.semantics.irreversible`）。
    :ivar modifies: 命令陈述它只改动的公开字段，按声明顺序（见
        :func:`~hypermorph.objects.semantics.modifies`）；``None`` 表示没有陈述，空元组
        表示陈述了不改任何公开字段。
    :ivar caller: 由调用者填入的那个关键字参数（见
        :class:`~hypermorph.objects.fields.Caller`）；它不在 ``parameters`` 里，客户端不传它。
        ``None`` 表示命令不需要知道是谁按的。
    """

    name: str
    parameters: tuple[ParameterDescriptor, ...]
    return_type: object
    description: str | None = None
    docstring: str | None = None
    return_schema: dict[str, Any] | None = None
    irreversible: bool = False
    modifies: tuple[str, ...] | None = None
    caller: ParameterDescriptor | None = None
    return_metadata: tuple[object, ...] = ()
    explanation: str | None = None
    returns: str | None = None
    raises: tuple[Raised, ...] = ()

    @property
    def read_only(self) -> bool:
        """陈述了不改任何公开字段（``@modifies()``）：也不发送消息，与其他只读事务共享对象锁。"""

        return self.modifies == ()


@dataclass(frozen=True, slots=True)
class Raised:
    """命令说明里写下的一种拒绝：``:raises 异常名: 说明``。

    :ivar type: 写下的异常名；``:raises:`` 后面没写名字时为 ``None``。
    :ivar description: 那一条的原文。
    """

    type: str | None
    description: str


@dataclass(frozen=True, slots=True)
class GuardDescriptor:
    """一个可用性守卫（见 :func:`~hypermorph.objects.semantics.guard`）。

    守卫是私有方法，这份描述只留在 Python 一侧，供 Runtime 计算不可用表；线上
    描述不携带它。界面与模型读取的是计算结果 ``Snapshot.unavailable``。

    :ivar method: 守卫方法名。
    :ivar commands: 守卫所守的命令名，按装饰器给出的顺序。
    """

    method: str
    commands: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ObjectLife:
    """一个身份的一生：Runtime 每打开一次对象发一个（:ref:`同一个身份，先后几生`）。

    同一个 Runtime 里按 ``order`` 比先后；``runtime`` 不同的两生只比相等。Python 一侧只用它比相等，
    比先后的是看的人（页面认面板）。

    :ivar runtime: 发号的 Runtime 创建时生成的标记。
    :ivar order: 这个 Runtime 里第几次打开，从 1 起。
    """

    runtime: str
    order: int


@dataclass(frozen=True, slots=True)
class ObjectDescriptor:
    """一个 LiveObject 实例的公开状态面与控制面描述。

    :ivar object_id: 应用传给 Runtime.open 的身份；尚未打开的类描述为 ``None``。
    :ivar name: 类名。
    :ivar qualname: 类的限定名。
    :ivar module: 定义类的模块名。
    :ivar fields: 按 Python 类定义顺序排列的公开状态字段。
    :ivar commands: 按 Python 方法定义顺序排列的公开命令。
    :ivar description: 类 docstring 的首个非空行；类自己没写时取领域父类的，都没写为 None，不取 ``LiveObject`` 的说明。
    :ivar docstring: 同一份类说明的全文；``description`` 是它的首行。
    :ivar explanation: 类说明里摘要之后的原文：终端的命令组与页面的对象读它。
    :ivar errors: 公开异常的完整限定名。
    :ivar schema_definitions: 字段、参数与返回值 schema 中 ``$ref`` 指向的共享
        定义，键为定义名。
    :ivar guards: 按声明顺序排列的可用性守卫；只在 Python 一侧，不进入线上描述。
    :ivar cold: 这个类有没有“此刻算不算冷”的判断（见 :func:`~hypermorph.objects.semantics.cold`）；
        此刻冷不冷随状态变化，不在描述里。
    :ivar cold_method: 那个判断的方法名。与守卫一样是私有方法，只在 Python 一侧，供 Runtime 求值；
        线上描述只带 ``cold``，由它还原的描述这里为 ``None``。
    :ivar life: 这个对象是它的身份的哪一生；对象装进 Runtime 时领号，类的描述与还没提交的打开为 ``None``。
        不进契约：同一个类每一次打开的契约相同。
    """

    object_id: str | None
    name: str
    qualname: str
    module: str
    fields: tuple[FieldDescriptor, ...]
    commands: tuple[CommandDescriptor, ...]
    description: str | None = None
    errors: tuple[str, ...] = ()
    docstring: str | None = None
    schema_definitions: dict[str, Any] | None = None
    guards: tuple[GuardDescriptor, ...] = ()
    cold: bool = False
    cold_method: str | None = None
    life: ObjectLife | None = None
    explanation: str | None = None
