"""线上载荷的结构来源。领域反射描述 Python 类，这些模型验证传输信封。

严格字段保留版本和参数的真实类型。默认值是否存在由输入字段集合表达，
因此 null 默认值与没有默认值在描述投影时保持区别。
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SkipValidation, model_validator

# 显式递归别名将 JSON 形状同时交给验证器与 TypeScript 生成器。
# 仅标注「任意 JSON」会在 schema 中丢失标量与容器的具体联合。
type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
# 值的 JSON Schema 本身是一个 JSON 对象；协议只承诺它是对象，具体关键字由
# JSON Schema 规范定义，不在这里重复建模。
type JsonSchemaValue = dict[str, JsonValue]


class Message(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class ParameterMessage(Message):
    name: str
    type: str
    kind: str
    required: bool
    description: str | None = None
    default: JsonValue = None
    metadata: list[JsonValue] = Field(default_factory=list)
    value_schema: JsonSchemaValue
    options_from: str | None = None


class KeptMessage(Message):
    survives: Literal["process", "power"]
    may_lose: float


class ResidentMessage(Message):
    last: int


class FieldMessage(Message):
    name: str
    type: str
    description: str | None = None
    update_mode: Literal["replace", "append", "collection", "mapping"]
    metadata: list[JsonValue] = Field(default_factory=list)
    default: JsonValue = None
    value_schema: JsonSchemaValue
    # 字段的生命周期，读法同 update_mode：写在 type 别名里的也在这里；metadata 只有外面一层写的。
    kept: KeptMessage | None = None
    resident: ResidentMessage | None = None


class RaisedMessage(Message):
    """命令说明里写下的一种拒绝：异常名（没写时为 null）与那一条的原文。"""

    type: str | None
    description: str


class MethodMessage(Message):
    name: str
    parameters: list[ParameterMessage]
    return_type: str
    description: str | None = None
    docstring: str | None = None
    # 说明切开以后的几段，都是原文（行内记号照留）；参数各有一格的读者读它们，读全文的读者读 docstring。
    explanation: str | None = None
    returns: str | None = None
    raises: list[RaisedMessage] = Field(default_factory=list)
    return_schema: JsonSchemaValue
    irreversible: bool = False
    # 命令陈述它只改动的公开字段；null 表示没有陈述，空列表表示不改任何字段。
    modifies: list[str] | None = None
    # 由请求的调用者填入的关键字参数；它不在 parameters 里，客户端不传它。
    caller: ParameterMessage | None = None


class LifeMessage(Message):
    """一个身份的一生：发号的 Runtime 的标记与它里面打开的次序；同一个 Runtime 里按次序比先后，否则只比相等。"""

    runtime: str
    order: int = Field(ge=1)


class DescriptorMessage(Message):
    object_id: str | None
    # 这个对象是它的身份的哪一生；类的描述为 null。同一身份关了又开时，看的人凭它分清先后几个对象。
    life: LifeMessage | None = None
    name: str
    qualname: str
    module: str
    description: str | None = None
    docstring: str | None = None
    explanation: str | None = None
    fields: list[FieldMessage]
    commands: list[MethodMessage]
    errors: list[str] = Field(default_factory=list)
    schema_definitions: dict[str, JsonSchemaValue] = Field(default_factory=dict)
    # 类有没有“此刻算不算冷”的判断；判断本身是私有方法，不上线，此刻冷不冷在快照里。
    cold: bool = False
    # 契约的标识，服务端用 objects.contracts.contract_id 算出；具体句柄只比较它，
    # 规范化规则因此只在 Python 一处。
    contract: str


class ErrorMessage(Message):
    identifier: str
    message: str
    arguments: list[JsonValue]
    data: dict[str, JsonValue]
    phase: Literal["admission", "execution", "input", "delivery"]
    executed: bool
    committed: bool


class CommandMessage(Message):
    object_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    args: list[JsonValue] = Field(default_factory=list)
    kwargs: dict[str, JsonValue] = Field(default_factory=dict)
    # 按参数名给出的值，由服务端照描述排成位置与关键字参数（runtime/arguments.py）。手里本来就是按名字的值的客户端
    # （页面、Node、生成的 TypeScript 句柄）用它；Python 客户端手里本来就是位置与关键字参数，用 args/kwargs。
    values: dict[str, JsonValue] | None = None
    # 这次请求背后是谁：连接声明一次，每条命令带着它；形状由命令的调用者参数检查。
    caller: str | None = None

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        if self.values is not None and self.model_fields_set & {"args", "kwargs"}:
            raise ValueError("a command gives its arguments either by name (values) or as args and kwargs, not both")
        return self


class SnapshotMessage(Message):
    version: int = Field(ge=0)
    # 状态的值不逐一校验：收下的一侧由 json.loads 解析出它们，只可能是 JSON 值（NaN 与无穷大也在其中，
    # 严格的 JsonValue 同样接受；服务端经 wire_json 把它们编成 null），这一层递归校验没有可能失败的地方，
    # 10 万条要几百毫秒。版本、state 是 dict、键是 str 照旧校验。只套在状态的值上：套在字段本身会让生成的
    # schema 多出一个 title，这份模型同时是 schema 与 TypeScript 类型的来源。
    state: dict[str, Annotated[JsonValue, SkipValidation]]
    # 此刻不能执行的命令到原因；与状态同属一个版本。
    unavailable: dict[str, str]
    # 领域的 @cold 判断此刻为真；与状态同属一个版本，类没有声明时总是 false。
    cold: bool


class WriteOperationMessage(Message):
    operation: Literal["replace", "append", "set"]
    path: str = Field(pattern="^/")
    value: JsonValue


class RemoveOperationMessage(Message):
    operation: Literal["remove"]
    path: str = Field(pattern="^/")


OperationMessage = Annotated[WriteOperationMessage | RemoveOperationMessage, Field(discriminator="operation")]


class UpdateMessage(Message):
    # 这份更新接在哪一版上：一次提交是 version - 1，空更新等于 version，追赶更新跨过几次提交。
    since: int = Field(ge=0)
    version: int = Field(ge=0)
    operations: list[OperationMessage]
    # 不可用表变化时整张交付；省略表示沿用上一版本的表。
    unavailable: dict[str, str] | None = None
    # 冷不冷变化时给出；省略表示与上一版本相同。
    cold: bool | None = None


class ObjectEventMessage(Message):
    """一份观察里的一项对象事件：``snapshot`` 与 ``update`` 带帧，``closed`` 与 ``removed`` 只带身份与一生。"""

    object_id: str
    life: LifeMessage
    frame: SnapshotMessage | UpdateMessage | None = None


class WatchOpenedMessage(Message):
    """观察流的第一项事件 ``opened``：这份观察的身份，声明请求以它找到观察。"""

    watch: str


class WatchCursor(Message):
    """客户端手里一个对象的哪一生、哪一版：断线重连以后，服务端从这一版接上（:ref:`暂停恢复与断线重连`）。"""

    runtime: str
    order: int = Field(ge=1)
    version: int = Field(ge=0)


class WatchedObjects(Message):
    """一份观察的完整期望状态：看哪些对象，其中哪些暂停，看不看目录。

    客户端每次发出完整声明，服务端与当前状态比较后加入、移除、暂停与恢复；
    重复同一份声明没有额外作用，断线重连后再声明一次即可。
    ``directory`` 为真时，目录也走这条观察流（``directory`` 事件，:ref:`目录在同一份观察里`）。

    ``since`` 说的是客户端手里有什么，不是期望的状态：只在把这个身份新加进组里时用，一生相同、近期增量接得上，
    就从那一版接上，交一份追赶更新，否则交基线；已经在组里的身份不看它（:ref:`暂停恢复与断线重连`）。
    """

    objects: list[str]
    paused: list[str] = Field(default_factory=list)
    directory: bool = False
    since: dict[str, WatchCursor] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _paused_objects_are_watched(self) -> Self:
        if stray := set(self.paused) - set(self.objects):
            raise ValueError(f"paused objects are not watched: {sorted(stray)}")
        if stray := set(self.since) - set(self.objects):
            raise ValueError(f"cursors are given for objects that are not watched: {sorted(stray)}")
        return self


class WatchDeclared(Message):
    """服务端对一份声明的回答：声明照样生效，``absent`` 列出其中要新加入、此刻却没有打开的身份。

    它们没有进组，同一份声明里的其余身份照常拿到基线；页面让持有它们的条目说“没有打开”（:ref:`声明里有的身份没有打开`）。
    """

    absent: list[str]


class ResultMessage(Message):
    object_id: str
    value: JsonValue
    snapshot: SnapshotMessage
    update: UpdateMessage


class ValueMessage(Message):
    """``POST /commands`` 的回答：只有这次命令的业务值。完整提交由 ``POST /commands/result`` 交付（ResultMessage）。"""

    value: JsonValue
