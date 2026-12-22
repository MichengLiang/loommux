"""字段默认值和声明元数据。工厂逐实例创建可变容器，描述反射读取同一份声明。"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from importlib.resources import files
from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast, overload

if TYPE_CHECKING:
    from pydantic import GetJsonSchemaHandler
    from pydantic_core import CoreSchema

UNSET = object()
MULTILINE_FORMAT = "multiline"
# 无头层的形状词（javascript/view 的 SHAPE_KINDS，build.mjs 写成 kinds.json，``build --check`` 守着两边一致）。前端那张表
# 里类型名、标记名与形状词是同一组键，同名就成了一个键（见 :ref:`一张表：前端点名`），所以描述类时拒绝；这里只读，不另写一份。
SHAPE_KINDS = frozenset(json.loads(files("hypermorph").joinpath("javascript/view/kinds.json").read_text(encoding="utf-8")))


@dataclass(frozen=True, slots=True)
class UpdateMode:
    """描述状态字段常见变化形状的传输提示。

    对象描述保留字段的常见变化形状。Runtime 从完整 Snapshot 推导变化时，
    使用 append 提示识别字符串或列表新增的后缀。

    它可以写在值里的任何一层：字段上，或者 TypedDict 的成员、mapping 的值、列表的元素上，推导就落在那一层
    （见 :ref:`普通 Python 与 self.state`）。字段一级的写进描述的 ``update_mode``，里面各层的写进所在那一层的 JSON Schema，
    关键字 ``updateMode``；可空的值上落在不是 ``None`` 的那一支。``append`` 只挂在文字与列表上，挂错了描述对象时报告
    ``TypeError``。

    :ivar value: ``replace``、``append``、``collection`` 或 ``mapping``。
    """

    value: Literal["replace", "append", "collection", "mapping"]

    def __get_pydantic_json_schema__(self, schema: CoreSchema, handler: GetJsonSchemaHandler) -> dict[str, Any]:
        generated = handler(schema)
        if "anyOf" in generated:
            return {**generated, "anyOf": [branch if branch.get("type") == "null" else {**branch, "updateMode": self.value} for branch in generated["anyOf"]]}
        return {**generated, "updateMode": self.value}


@dataclass(frozen=True, slots=True)
class OptionsFrom:
    """声明参数只能取对象某个状态字段提供的值。

    mapping 字段提供它的键，集合字段提供它的成员。这是一项可以检查的事实：
    界面把参数画成随状态更新的选择框，模型读到同一组取值，Runtime 在执行时
    按当前状态检查取值，绕过界面的调用同样被拒绝。取值集合在执行时才取得，
    因为命令排队期间集合可能已经变化（见 :ref:`语义词汇只陈述领域事实`）。

    参数类型允许 ``None`` 时，``None`` 表示不选，不与集合比较；元数据可以挂在整个
    参数上（``Annotated[str | None, OptionsFrom("slots")]``），也可以挂在取值上
    （``Annotated[str, OptionsFrom("slots")] | None``）。

    :ivar field: 同一对象上提供取值的公开状态字段名。
    """

    field: str


@dataclass(frozen=True, slots=True)
class Multiline:
    """声明一段文字可以分成几行、几段来写。

    这是值本身的事实，换一块屏幕仍然成立：发布说明、评论可以分段，名字与标签只有
    一行。界面据此画多行输入框、显示时保留换行；模型读到 help 里的“可以分行”，
    知道换行是期待的写法；手表据此知道这段文字放不下。它不是约束，不改变检查：
    不带它的 ``str`` 同样接受换行，只有一行的文字由 ``pattern`` 声明。

    JSON Schema 里写作字符串上的 ``"format": "multiline"``：JSON Schema 允许自定义的
    格式名，校验器只把它当作注解。可空的值可以把它挂在整个值上
    （``Annotated[str | None, Multiline()]``），也可以挂在取值上
    （``Annotated[str, Multiline()] | None``）；两种写法都落在字符串那一支上，拆开可空
    外壳以后仍读得到。挂在不是文字的值上时，描述对象就报告 ``TypeError``。
    """

    def __get_pydantic_json_schema__(self, schema: CoreSchema, handler: GetJsonSchemaHandler) -> dict[str, Any]:
        generated = handler(schema)
        branches = generated.get("anyOf", [generated])
        if not any(branch.get("type") == "string" for branch in branches):
            raise TypeError(f"Multiline() describes text, not {generated}")
        marked = [{**branch, "format": MULTILINE_FORMAT} if branch.get("type") == "string" else branch for branch in branches]
        return {**generated, "anyOf": marked} if "anyOf" in generated else marked[0]


# 原料按 pydantic 核心 schema 的类型认：JSON 类型分不清 Decimal（序列化成 string）与 str，也分不清 bool 与 int。
_CORE_TYPES: dict[type, str] = {
    str: "str",
    int: "int",
    float: "float",
    Decimal: "decimal",
    bool: "bool",
    bytes: "bytes",
    datetime: "datetime",
    date: "date",
    time: "time",
    timedelta: "timedelta",
    list: "list",
    tuple: "tuple",
    dict: "dict",
    set: "set",
    frozenset: "frozenset",
}
# 不改变原料、只包住它的核心 schema：默认值、可空、校验函数。
_CORE_WRAPPERS = frozenset({"default", "nullable", "function-after", "function-before", "function-wrap"})
# 引用到共享定义（type 别名、dataclass）的位置只看得到 JSON 定义；一个 JSON 类型对应几种原料。
_JSON_TYPES: dict[str, frozenset[str]] = {
    "string": frozenset({"str", "decimal", "datetime", "date", "time", "timedelta", "bytes"}),
    "integer": frozenset({"int"}),
    "number": frozenset({"float", "decimal"}),
    "boolean": frozenset({"bool"}),
    "array": frozenset({"list", "tuple", "set", "frozenset"}),
    "object": frozenset({"dict"}),
}


class Mark:
    """一句只管带到的声明：Runtime 不读它，SDK 把它原样交给每一位读者。

    给人读的话、文字的文法、数的单位，以及应用自己的任何领域事实，都是放进 ``Annotated`` 的标记
    （见 :ref:`Annotated 是元语言：标记`）。子类是冻结的 dataclass：类名是标记的名字，字段是它带的话，字段的值是
    JSON 值。SDK 发的词与应用自己造的词造法相同::

        @dataclass(frozen=True)
        class Currency(Mark, on=(int, float, Decimal)):
            \"\"\"这个数是哪种货币的金额。\"\"\"

            code: str

    类定义里的 ``on=`` 说明它挂在哪种原料上，一个类型或几个类型的元组；不写就是什么值都可以挂。

    标记把自己写进这个值的 JSON Schema：``marks`` 列表里按声明的顺序追加 ``{"mark": 名字, …字段}``。
    schema 随描述到达页面、help 与 MCP，值嵌套到哪里它就跟到哪里，所以同一种写法放在顶层字段、参数、
    返回值、记录的字段、``type`` 别名与可空值的取值上，读者读到的相同（:ref:`带得到，处处一样`）。可空的
    值上，标记落在不是 ``None`` 的那一支；挂在引用（dataclass、别名）上时，``marks`` 并列在 ``$ref`` 旁。

    标记不是约束，不改变检查。挂错原料、子类不是冻结的 dataclass、字段的值不是 JSON 值、字段名用了
    ``mark``，描述类时报告 ``TypeError``：与 ``Multiline`` 挂在数上是同一个时刻。
    """

    __slots__ = ()
    _on: ClassVar[tuple[type, ...] | None] = None

    def __init_subclass__(cls, *, on: type | tuple[type, ...] | None = None, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if cls.__name__ in SHAPE_KINDS:
            raise TypeError(f"Mark {cls.__name__!r} has the name of a shape word; in the matching table they would be one key")
        if on is None:
            return
        materials = on if isinstance(on, tuple) else (on,)
        if not materials or not all(isinstance(material, type) for material in materials):
            raise TypeError(f"{cls.__name__}: on= takes a type or a tuple of types, not {on!r}")
        cls._on = materials

    def __get_pydantic_json_schema__(self, schema: CoreSchema, handler: GetJsonSchemaHandler) -> dict[str, Any]:
        generated = handler(schema)
        record = self._record()
        if self._on is not None and not _admits(self._on, cast(Mapping[str, Any], schema), handler, generated):
            wanted = ", ".join(material.__name__ for material in self._on)
            raise TypeError(f"{type(self).__name__} describes {wanted}, not {generated}")
        return self._written(generated, record, handler)

    def _written(self, generated: dict[str, Any], record: dict[str, Any], handler: GetJsonSchemaHandler) -> dict[str, Any]:
        """把这句声明写进这一处的 schema。默认追加进 ``marks``；用 JSON Schema 自己的键说话的词覆写它。"""

        del handler
        return _placed(generated, record)

    def _record(self) -> dict[str, Any]:
        cls = type(self)
        # dataclasses 没有公开“冻结了没有”的问法；__dataclass_params__ 是它在每个被装饰的类上记下的参数。
        if not is_dataclass(cls) or not cast(Any, cls).__dataclass_params__.frozen:
            raise TypeError(f"{cls.__name__} must be a frozen dataclass to be a Mark")
        values = {field.name: getattr(self, field.name) for field in fields(cls)}
        if "mark" in values:
            raise TypeError(f"{cls.__name__}: a Mark's field cannot be named 'mark'; the name is the class name")
        try:
            json.dumps(values, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise TypeError(f"{cls.__name__}'s fields must be JSON values: {error}") from error
        return {"mark": cls.__name__, **values}


def _placed(generated: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    """把标记写进 schema：可空的值写在不是 ``None`` 的那一支，读者拆开可空外壳以后照样读得到。"""

    branches = cast(list[dict[str, Any]], generated.get("anyOf", []))
    present = [branch for branch in branches if branch != {"type": "null"}]
    if len(branches) != 2 or len(present) != 1:
        return _with_mark(generated, record)
    return {**generated, "anyOf": [_with_mark(branch, record) if branch is present[0] else branch for branch in branches]}


def _with_mark(schema: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    return {**schema, "marks": [*schema.get("marks", []), record]}


def _admits(on: tuple[type, ...], schema: Mapping[str, Any], handler: GetJsonSchemaHandler, generated: dict[str, Any]) -> bool:
    """这一处的原料是不是 ``on`` 里的一种。看不清的时候放行：漏报一次挂错，好过拒绝一句写对了的声明。"""

    found = _core_materials(schema)
    if found is not None:
        return any(_CORE_TYPES.get(material) in found or any(isinstance(item, type) and issubclass(item, material) for item in found) for material in on)
    if any(material not in _CORE_TYPES for material in on):
        return True
    try:
        target = handler.resolve_ref_schema(generated)
    except LookupError:
        return True
    options = target.get("anyOf", [target])
    kinds = {kind for option in options for kind in _JSON_TYPES.get(option.get("type", ""), frozenset())}
    return any(_CORE_TYPES[material] in kinds for material in on)


def _core_materials(schema: Mapping[str, Any]) -> set[object] | None:
    """核心 schema 的类型名，以及它带着的类；引用到共享定义时看不到，为 ``None``。"""

    kind = schema["type"]
    if kind in _CORE_WRAPPERS:
        return _core_materials(schema["schema"])
    if kind == "union":
        found: set[object] = set()
        for choice in schema["choices"]:
            inner = _core_materials(choice[0] if isinstance(choice, tuple) else choice)
            if inner is None:
                return None
            found |= inner
        return found
    if kind == "definition-ref":
        return None
    return {kind, schema["cls"]} if "cls" in schema else {kind}


@dataclass(frozen=True, slots=True)
class Title(Mark):
    """它叫什么：一个短的名字，画在展签与表头上，模型在 help 里读到同一个名字。

    写进这个值的 JSON Schema 的 ``title``，与 pydantic 的 ``Field(title=…)`` 是同一个键：写在哪一层就落在哪一层，
    读者把引用旁、可空外壳上与取值上的合起来读，外面一层优先（见 :ref:`给人读的话`）。没写 ``Title`` 的值没有
    标题，读者显示它的标识符，不从说明里裁一个出来。

    :ivar text: 名字。
    """

    text: str

    def _written(self, generated: dict[str, Any], record: dict[str, Any], handler: GetJsonSchemaHandler) -> dict[str, Any]:
        del record, handler
        return {**generated, "title": self.text}


@dataclass(frozen=True, slots=True)
class Description(Mark):
    """它是什么意思：一句或几句解释，人想知道更多时才读；它叫什么由 :class:`Title` 说。

    写进这个值的 JSON Schema 的 ``description``，与 pydantic 的 ``Field(description=…)`` 是同一个键，落位的规矩同
    :class:`Title`。字段与参数描述里的 ``description`` 就取自这里；参数没写它时，docstring 里 ``:param:`` 的那一句
    作为它的解释。

    :ivar text: 解释。
    """

    text: str

    def _written(self, generated: dict[str, Any], record: dict[str, Any], handler: GetJsonSchemaHandler) -> dict[str, Any]:
        del record, handler
        return {**generated, "description": self.text}


# ValueTitles 与 ValueDescriptions 各自直接继承 Mark：私有的共同基类会出现在参考页的基类里，成了读者找不到的名字。
# 两个类的 __hash__ 都要显式写：冻结的 dataclass 按字段生成的哈希碰到 dict 会失败，而注解要可哈希，适配器才能按注解缓存。
@dataclass(frozen=True, slots=True, init=False)
class ValueTitles(Mark):
    """每个取值叫什么：取值仍是程序与模型照着说话的那个词，人在屏幕上读到的是它的标题。

    ``ValueTitles(auto="自动", manual="手动")``；取值不是合法的关键字时传一个映射。只挂在取值有限的类型上
    （``Literal``、枚举），键不是这个类型的取值时，描述类就报告 ``TypeError``。键按 JSON 对象的键写：
    ``Literal[1, 2]`` 的键是 ``"1"``、``"2"``。

    :ivar values: 取值 → 标题。
    """

    values: dict[str, str]

    def __init__(self, values: Mapping[str, str] | None = None, /, **words: str) -> None:
        object.__setattr__(self, "values", _value_words(type(self), values, words))

    def __hash__(self) -> int:
        return hash((type(self), tuple(self.values.items())))

    def _written(self, generated: dict[str, Any], record: dict[str, Any], handler: GetJsonSchemaHandler) -> dict[str, Any]:
        return _placed(_values_checked(self, generated, handler), record)


@dataclass(frozen=True, slots=True, init=False)
class ValueDescriptions(Mark):
    """每个取值是什么意思：``ValueDescriptions(away="出门期间多浇一些")``。写法与检查同 :class:`ValueTitles`。

    :ivar values: 取值 → 解释。
    """

    values: dict[str, str]

    def __init__(self, values: Mapping[str, str] | None = None, /, **words: str) -> None:
        object.__setattr__(self, "values", _value_words(type(self), values, words))

    def __hash__(self) -> int:
        return hash((type(self), tuple(self.values.items())))

    def _written(self, generated: dict[str, Any], record: dict[str, Any], handler: GetJsonSchemaHandler) -> dict[str, Any]:
        return _placed(_values_checked(self, generated, handler), record)


def _value_words(cls: type, values: Mapping[str, str] | None, words: Mapping[str, str]) -> dict[str, str]:
    merged = {**(values or {}), **words}
    if not all(isinstance(key, str) and isinstance(text, str) for key, text in merged.items()):
        raise TypeError(f"{cls.__name__} maps each value to a string: {merged!r}")
    return merged


def _values_checked(mark: ValueTitles | ValueDescriptions, generated: dict[str, Any], handler: GetJsonSchemaHandler) -> dict[str, Any]:
    """取值的话只挂在取值有限的值上，键都是它的取值；不合格时描述类就报告。"""

    name = type(mark).__name__
    allowed = _finite_values(generated, handler)
    if allowed is _NOT_FINITE:
        raise TypeError(f"{name} describes a value with a finite set of choices, not {generated}")
    if isinstance(allowed, frozenset) and (unknown := sorted(set(mark.values) - allowed)):
        raise TypeError(f"{name}: {unknown} are not values of this type; its values are {sorted(allowed)}")
    return generated


@dataclass(frozen=True, slots=True)
class Language(Mark, on=str):
    """这段文字用哪种文法写成，交给认得这种文法的引擎去解释：排版的、高亮的；模型本来就认得这些名字。

    名字取围栏代码块信息串的那一套（``markdown``、``python``、``sql``、``diff``……；带颜色转义码的终端输出是 ``ansi``），
    文法是开放的集合，SDK 只管带到。
    标了文法的文字按多行对待。只挂在文字上。

    :ivar name: 文法的名字。
    """

    name: str


@dataclass(frozen=True, slots=True)
class Unit(Mark, on=(int, float, Decimal)):
    """这个数的单位：``Unit("°C")``、``Unit("ml")``。只挂在数上。

    不沿用 ``annotated_types.Unit``：pydantic 建核心 schema 时把它整个丢掉，任何读者都看不到（Hypermorph#101）。

    :ivar unit: 单位的写法，读者照原样显示。
    """

    unit: str


_NOT_FINITE = object()


def _finite_values(generated: dict[str, Any], handler: GetJsonSchemaHandler) -> frozenset[str] | object | None:
    """这一处的取值集合（按 JSON 对象的键写）；取值不有限时为 ``_NOT_FINITE``，引用还解不开时为 ``None``（放行）。"""

    branches = [branch for branch in generated.get("anyOf", [generated]) if branch != {"type": "null"}]
    if len(branches) != 1:
        return _NOT_FINITE
    try:
        target = handler.resolve_ref_schema(branches[0]) if "$ref" in branches[0] else branches[0]
    except LookupError:
        return None
    if "enum" in target:
        values = target["enum"]
    elif "const" in target:
        values = [target["const"]]
    else:
        return _NOT_FINITE
    return frozenset(value if isinstance(value, str) else json.dumps(value) for value in values)


@dataclass(frozen=True, slots=True)
class Caller:
    """声明一个参数由这次请求的调用者填入：谁按下了这条命令。

    几个人、几位模型操作同一组对象时，会留下痕迹的命令要记下是谁做的：谁发起了这次实验、
    谁写了这条评论。调用者不是这条命令的输入，而是这次请求的事实，和对象身份一样属于
    请求的信封；连接（``PythonClient``、``Workbench``、页面的观察）声明一次自己是谁，此后每条
    命令都带着它。命令以一个关键字参数声明它要知道调用者::

        async def comment(self, text: str, *, by: Annotated[Person, Caller()]) -> None: ...

    Runtime 在接纳之前从请求取出调用者，按参数注解解析后填进这个参数，所以调用者的
    形状（长度、``pattern``）与普通参数一样在三个口子上检查。参数不进入命令的公开参数，
    客户端不传它，传了被拒绝；参数有默认值时，没有声明调用者的请求取默认值，没有默认值
    时这样的请求在接纳前被拒绝。直接调用 Python 方法（测试、领域内部组合）照常传它。

    守卫只读对象自己的状态：不可用表随状态交给每一位观察者，大家看到的是同一个对象。
    要按“是谁”给出不同的答复，写在方法的正文里，那里拿得到这个参数（见
    :ref:`调用者 <调用者：命令记下是谁按的>`）。
    """


@dataclass(frozen=True, slots=True)
class Kept:
    """这份值要活过哪一次死亡，提交以后最多可以丢最近多久。

    生命周期是值本身的事实，换一块屏幕照样成立，所以与 ``Description``、``UpdateMode`` 同族，
    挂在状态字段的 ``Annotated`` 里（见 :ref:`生命周期的声明`）。它只是一句声明：照着
    去写、去恢复的是存储（:ref:`persistence-store-object`）；没有一位存储管这个类时什么都不发生。
    不写它的字段只活在这一次打开里。

    要活过死亡的时间必须是墙上的时间（``time.time()``）：``anyio.current_time()``、
    ``time.monotonic()`` 的读数只在这一个进程里有意义，读回来是一个毫无意义的数。两者都是
    ``float``，这一条检查不出来。

    取值在描述类时检查，不自洽时报 ``TypeError``：注解里的构造在 ``get_type_hints`` 求值时
    才执行，在那里抛出的 ``TypeError`` 会被当作前向引用未解析而吞掉。

    :ivar survives: ``"process"``：活过进程退出（宿主停止、留守期满自己熄灯、kill -9）；
        ``"power"``：还要活过断电。
    :ivar may_lose: 提交以后最多可以晚多少秒才写下，不小于 0。``0`` 是看见就写；``2.0`` 是两秒内
        写下，进程在这两秒里死去，丢的最多是这两秒。
    """

    survives: Literal["process", "power"] = "process"
    may_lose: float = 0.0


@dataclass(frozen=True, slots=True)
class Resident:
    """一份只增不减的记录，写下以后内存里只留最后 ``last`` 条，更早的在盘上。

    只能挂在 ``list``、声明了 ``UpdateMode("append")`` 与 :class:`Kept` 的状态字段上：只增不减，
    条目离开内存才有确定的含义（变冷，不是被删）；离开内存的条目要有地方去。取值与前提在描述类时
    检查，不成立时报 ``TypeError``（见 :ref:`生命周期的声明`）。

    :ivar last: 常驻内存的条数，至少为 1。
    """

    last: int


class StateField:
    """为每个对象创建独立默认值的状态字段描述器。

    不可变默认值可直接写成类属性。列表、字典等可变默认值通过工厂逐实例
    创建，否则不同对象会意外共享同一容器。
    """

    def __init__(
        self,
        default: object = UNSET,
        *,
        default_factory: object = UNSET,
    ) -> None:
        """创建字段描述器。

        :param default: 直接使用的默认值。
        :param default_factory: 每个实例首次读取字段时调用的无参工厂。
        :raises TypeError: 同时提供两种默认值、两者都未提供或工厂不可调用时抛出。
        """

        if default is not UNSET and default_factory is not UNSET:
            raise TypeError("state_field accepts default or default_factory, not both")
        if default is UNSET and default_factory is UNSET:
            raise TypeError("state_field needs a default or default_factory")
        if default_factory is not UNSET and not callable(default_factory):
            raise TypeError("default_factory must be callable")
        self.default = default
        self.default_factory = default_factory
        self.name: str | None = None

    def __set_name__(self, owner: type[object], name: str) -> None:
        """记录字段名，使描述器能在实例字典中保存该字段的值。

        :param owner: 声明此描述器的类。
        :param name: 类体中绑定给描述器的字段名。
        """

        del owner
        self.name = name

    def __get__(self, instance: object | None, owner: type[object] | None = None) -> object:
        """读取字段；类访问返回描述器，实例访问返回独立状态值。

        :param instance: 字段所属实例；为 ``None`` 时表示类访问。
        :param owner: 执行类访问时的类对象。
        :returns: 描述器本身或实例字段值。
        :raises RuntimeError: 描述器尚未绑定字段名时抛出。
        """

        del owner
        if instance is None:
            return self
        if self.name is None:
            raise RuntimeError("state_field was accessed before __set_name__")
        values = vars(instance)
        if self.name not in values:
            if self.default_factory is UNSET:
                values[self.name] = self.default
            else:
                factory = cast(Callable[[], object], self.default_factory)
                values[self.name] = factory()
        return values[self.name]

    def __set__(self, instance: object, value: object) -> None:
        """写入实例字段；Runtime 在方法完成后取得公开状态。

        :param instance: 字段所属实例。
        :param value: 新字段值。
        :raises RuntimeError: 描述器尚未绑定字段名时抛出。
        """

        if self.name is None:
            raise RuntimeError("state_field was assigned before __set_name__")
        values = vars(instance)
        values[self.name] = value


class PublicField:
    """包住公开字段原有的类属性，使读写经过对象自己的事务。

    对象打开以后，Runtime 是它公开状态唯一的提交边界：事务之外的赋值不会成为
    一次提交，却会被下一条无关命令的物化当作它的改动交付，或被它的失败回滚抹掉
    （见 :ref:`记录属于事务，不属于实例`）。赋值是 Python 唯一必经的那一步，所以检查放在这里。
    只读事务里，读写都落在这条事务自己的已提交副本上，同时执行的只读命令互不看见、
    互不牵连。
    原有的类属性（``state_field`` 的描述器、普通默认值，或什么都没有）原样保留在
    ``inner`` 里，读取与默认值语义不变；反射读默认值时看穿这一层。
    """

    def __init__(self, name: str, inner: object) -> None:
        self.name = name
        self.inner = inner

    def __get__(self, instance: object | None, owner: type[object] | None = None) -> object:
        # 懒导入：顶层导入会成环（descriptors → fields → live → descriptors）。拆出独立的
        # 事务记录模块可以解开，但会搬动参考文档里 live 的 automodule，不值得。
        from .live import field_access

        if instance is not None and (view := field_access(cast(Any, instance), self.name)) is not None:
            return view.read(self.name)
        return self._read(instance, owner)

    def _read(self, instance: object | None, owner: type[object] | None) -> object:
        """按原有类属性的语义取值，不经过事务。"""

        if isinstance(self.inner, StateField):
            return self.inner.__get__(instance, owner)
        if instance is not None and self.name in vars(instance):
            return vars(instance)[self.name]
        if self.inner is UNSET:
            raise AttributeError(self.name)
        return self.inner

    def __set__(self, instance: object, value: object) -> None:
        from .live import field_access

        if (view := field_access(cast(Any, instance), self.name, writing=True)) is not None:
            view.write(self.name, value)
            return
        if isinstance(self.inner, StateField):
            self.inner.__set__(instance, value)
        else:
            vars(instance)[self.name] = value


def read_field(instance: object, name: str) -> object:
    """SDK 自己读一个公开字段：与领域读到同一个值，但不算这次事务碰过它。

    写事务只物化、比较与回滚碰过的字段，所以“碰过”只该记下领域代码的读写；SDK 为
    检查参数或物化而读，不说明方法动过这个字段。只读事务里照样读它自己的视图，读到的
    仍是已提交状态。对象没有打开时类上没有 :class:`PublicField`，就是普通的属性读取。
    """

    from .live import read_only_view

    for klass in type(instance).__mro__:
        if name in vars(klass):
            attribute = vars(klass)[name]
            if not isinstance(attribute, PublicField):
                break
            if (view := read_only_view(cast(Any, instance))) is not None:
                return view.read(name)
            return attribute._read(instance, type(instance))
    return getattr(instance, name)


@overload
def state_field[T](default: T, *, default_factory: object = UNSET) -> T: ...


@overload
def state_field[T](
    default: object = UNSET,
    *,
    default_factory: Callable[[], T],
) -> T: ...


def state_field(
    default: object = UNSET,
    *,
    default_factory: object = UNSET,
) -> object:
    """声明一个可选用逐实例默认工厂的状态字段。

    类体保存描述器标记，实例访问得到字段值；重载因此向类型检查器暴露
    实例侧字段类型，而运行时实现返回描述器。

    LiveObject 不是 dataclass，字段写法却与 dataclass 一样：默认值写成 ``dataclasses.field(...)`` 时，描述这个类
    就报 ``TypeError``，指向这里。

    :param default: 不可变或调用方明确共享的默认值。
    :param default_factory: 为每个实例生成独立默认值的无参工厂。
    :returns: 在类体中绑定的状态字段描述器。
    :raises TypeError: 默认值参数组合不合法时抛出。
    """

    return StateField(default, default_factory=default_factory)
