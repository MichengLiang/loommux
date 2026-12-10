import type { DescriptorMessage, SnapshotMessage } from "../protocol.js";

type JsonValue = SnapshotMessage["state"][string];

/** 一句只管带到的声明：``mark`` 是标记的名字（Python 里的类名），其余是它带的话。 */
export interface Mark {
  mark: string;
  [field: string]: JsonValue;
}

/**
 * 声明处说过的话，每一层形状都带着；没说的项没有，``marks`` 没有时是空数组。由外向里合并：
 * ``$ref`` 旁与可空外壳上写的盖过取值与定义里的，同名的标记外层优先。
 */
export interface Declared {
  /** 类型的名字：``type`` 别名与类的 ``__name__``\ 。 */
  name?: string;
  title?: string;
  description?: string;
  examples?: JsonValue[];
  marks: Mark[];
}

/** 值的展示形状：从 JSON Schema 推出，不规定外观。 */
export type Shape = Declared & (
  | { kind: "toggle" }
  | { kind: "choice"; values: JsonValue[]; source: string | null }
  | {
      kind: "range" | "number"; integer: boolean;
      minimum?: number; maximum?: number;
      exclusiveMinimum?: number; exclusiveMaximum?: number; multipleOf?: number;
    }
  | { kind: "text"; minLength?: number; maxLength?: number; pattern?: string; format?: string }
  /** ``datetime``、``date``、``timedelta`` 与 URL 类型：值是线上的原文（ISO 8601 的时刻、日子与时长，地址）。 */
  | { kind: "time" | "date" | "duration" | "link" }
  | { kind: "log" }
  /** 一份 ``Content``：值是 ``{sha256, size, media_type}``，字节经内容路由上传与取回。 */
  | { kind: "file" }
  | { kind: "collection"; items: Shape }
  | { kind: "tuple"; items: Shape[] }
  /** ``keys`` 是键的形状：总是文字，带着键上说过的话（``type TaskId = Annotated[str, Title("编号")]`` 的“编号”）。 */
  | { kind: "mapping"; keys: Shape; values: Shape }
  | { kind: "record"; fields: { name: string; required: boolean; shape: Shape }[] }
  | { kind: "optional"; inner: Shape }
  /**
   * 几种形状的并集（``A | B``，不止一种非空取值）：``options`` 是每一支；``discriminator`` 是 pydantic 写下的判别键名。
   * 一个值属于哪一支由 :func:`branchOf` 说；还能是 ``null`` 时外面包一层 ``optional``。
   */
  | { kind: "union"; options: Shape[]; discriminator?: string }
  | { kind: "unknown"; schema: unknown }
);

export type ShapeKind = Shape["kind"];

/** 全部形状词；应用的类型名与标记名不能与它们相同。 */
export declare const SHAPE_KINDS: readonly ShapeKind[];

export interface FieldView {
  name: string;
  /** 声明处说的标题（``shape.title``\ ）；没说时为 null，显示标识符。 */
  title: string | null;
  description: string | null;
  updateMode: "replace" | "append" | "collection" | "mapping";
  shape: Shape;
  /**
   * 字段声明的 ``Kept``：活过哪一次死亡（``"process"`` 进程退出，``"power"`` 断电），最多丢最近几秒
   * （``0`` 为看见就写）。没有声明时为 null：它只活在这一次打开里。
   */
  kept: { survives: "process" | "power"; mayLose: number } | null;
  /** 字段声明的 ``Resident``：内存里只留最后几条，更早的在盘上。没有声明时为 null。 */
  resident: { last: number } | null;
  value: JsonValue;
  /** 在 ``modifies`` 里陈述改动这个字段的命令，按命令顺序。 */
  modifiedBy: string[];
  /** 这个字段的设值器（见 ``CommandView.sets``）；没有时为 null。 */
  setter: string | null;
}

export interface ParameterView {
  name: string;
  title: string | null;
  description: string | null;
  kind: "positional_only" | "positional_or_keyword" | "var_positional" | "keyword_only" | "var_keyword";
  variadic: boolean;
  required: boolean;
  hasDefault: boolean;
  default?: JsonValue;
  /** ``OptionsFrom`` 指向的字段；此时 shape 是取值来自当前状态的 choice。 */
  optionsFrom: string | null;
  shape: Shape;
  /**
   * 描述里参数的原样 JSON Schema（验证模式，2020-12）；引用了共享定义时带着 ``$defs``，一份拿出去就能编译。
   * ``OptionsFrom`` 的取值随状态，不在这里，在 ``shape`` 里。同一份描述里它是同一个对象。
   */
  schema: unknown;
}

/** 命令说明里的一条 ``:raises``：写下的异常名（没写时为 null）与说明的原文。 */
export interface RaisedView {
  type: string | null;
  description: string;
}

export interface CommandView {
  name: string;
  /** 说明的摘要行，原文。 */
  description: string | null;
  /** 摘要之后的解释，原文：行内记号照留，字段已经切走；没有时为 null。 */
  explanation: string | null;
  /** ``:returns:`` 的原文；没写时为 null。 */
  returns: string | null;
  /** ``:raises:`` 一条一项，按写下的先后。 */
  raises: RaisedView[];
  irreversible: boolean;
  /** 命令陈述它只改动的字段；null 表示没有陈述，空数组表示不改任何字段。 */
  modifies: string[] | null;
  /**
   * 命令是这个字段的设值器：只陈述改动这一个字段，只有一个非可变参数，参数与字段的
   * 展示形状相同，参数的取值也不来自 ``OptionsFrom``。否则为 null。
   */
  sets: string | null;
  result: Shape;
  parameters: ParameterView[];
  /**
   * 由调用者填入的参数（Python 的 ``Caller()``）：命令记下是谁按的。它不在 ``parameters``
   * 里，表单不画它；``required`` 为 true 时，连接没有声明调用者，命令就被拒绝。问人名字的
   * 那一处（登录）按它的 ``shape`` 判断名字合不合格。命令不需要知道是谁按的时为 null。
   */
  caller: ParameterView | null;
  /** action：没有参数；choice：唯一参数取值有限；form：其余。 */
  kind: "action" | "choice" | "form";
  available: boolean;
  /** 守卫给出的原因；命令此刻可以执行时为 null。 */
  unavailable: string | null;
}

export interface ObjectView {
  objectId: string | null;
  name: string;
  /** 类说明的摘要行，原文。 */
  description: string | null;
  /** 类说明摘要之后的解释，原文；没有时为 null。 */
  explanation: string | null;
  version: number;
  fields: FieldView[];
  commands: CommandView[];
}

export declare function resolveView(
  descriptor: DescriptorMessage,
  snapshot: { version: number; state: SnapshotMessage["state"]; unavailable?: Record<string, string> },
): ObjectView;

export declare function shapeOf(
  schema: unknown, definitions?: Record<string, unknown>, visiting?: Set<string>,
): Shape;

/** 一个形状上某个标记带的话（不含 ``mark`` 键）；没有这个标记时为 ``undefined``\ 。 */
export declare function markOf(shape: Shape, name: string): Record<string, JsonValue> | undefined;

/**
 * 一个值属于并集的哪一支：只看值线上的类型，恰好一支装得下就是它；几支都装得下时看记录的判别键；还分不出来交回
 * ``unknown``（docs/explanation/matching/spec.rst）。
 */
export declare function branchOf(shape: Shape & { kind: "union" }, value: unknown): Shape;

