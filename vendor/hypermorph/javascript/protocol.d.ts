/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "Sha256".
 */
export type Sha256 = string;
export type Size = number;
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "MediaType".
 */
export type MediaType = string;
export type ObjectId = string | null;
export type Runtime = string;
export type Order = number;
export type Name = string;
export type Qualname = string;
export type Module = string;
export type Description = string | null;
export type Docstring = string | null;
export type Explanation = string | null;
export type Name1 = string;
export type Type = string;
export type Description1 = string | null;
export type UpdateMode = "replace" | "append" | "collection" | "mapping";
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "JsonValue".
 */
export type JsonValue =
  | string
  | number
  | boolean
  | JsonValue[]
  | {
      [k: string]: JsonValue;
    }
  | null;
export type Metadata = JsonValue[];
export type Survives = "process" | "power";
export type MayLose = number;
export type Last = number;
export type Fields = FieldMessage[];
export type Name2 = string;
export type Name3 = string;
export type Type1 = string;
export type Kind = string;
export type Required = boolean;
export type Description2 = string | null;
export type Metadata1 = JsonValue[];
export type OptionsFrom = string | null;
export type Parameters = ParameterMessage[];
export type ReturnType = string;
export type Description3 = string | null;
export type Docstring1 = string | null;
export type Explanation1 = string | null;
export type Returns = string | null;
export type Type2 = string | null;
export type Description4 = string;
export type Raises = RaisedMessage[];
export type Irreversible = boolean;
export type Modifies = string[] | null;
export type Commands = MethodMessage[];
export type Errors = string[];
export type Cold = boolean;
export type Contract = string;
export type Identifier = string;
export type Message = string;
export type Arguments = JsonValue[];
export type Phase = "admission" | "execution" | "input" | "delivery";
export type Executed = boolean;
export type Committed = boolean;
export type ObjectId1 = string;
export type Frame = SnapshotMessage | UpdateMessage | null;
export type Version = number;
export type Cold1 = boolean;
export type Since = number;
export type Version1 = number;
export type Operation = "replace" | "append" | "set";
export type Path = string;
export type Operation1 = "remove";
export type Path1 = string;
export type Operations = (WriteOperationMessage | RemoveOperationMessage)[];
export type Unavailable1 = {
  [k: string]: string;
} | null;
export type Cold2 = boolean | null;
export type ObjectId2 = string;
export type Runtime1 = string;
export type Order1 = number;
export type Version2 = number;
export type Absent = string[];
export type Watch = string;
export type Objects = string[];
export type Paused = string[];
export type Directory = boolean;

export interface HypermorphMessages {
  [k: string]: unknown;
}
/**
 * 一份字节的引用：内容仓按 ``sha256`` 找到它，``media_type`` 说它是什么。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "Content".
 */
export interface Content {
  sha256: Sha256;
  size: Size;
  media_type: MediaType;
  [k: string]: unknown;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "DescriptorMessage".
 */
export interface DescriptorMessage {
  object_id: ObjectId;
  life?: LifeMessage | null;
  name: Name;
  qualname: Qualname;
  module: Module;
  description?: Description;
  docstring?: Docstring;
  explanation?: Explanation;
  fields: Fields;
  commands: Commands;
  errors?: Errors;
  schema_definitions?: SchemaDefinitions;
  cold?: Cold;
  contract: Contract;
}
/**
 * 一个身份的一生：发号的 Runtime 的标记与它里面打开的次序；同一个 Runtime 里按次序比先后，否则只比相等。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "LifeMessage".
 */
export interface LifeMessage {
  runtime: Runtime;
  order: Order;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "FieldMessage".
 */
export interface FieldMessage {
  name: Name1;
  type: Type;
  description?: Description1;
  update_mode: UpdateMode;
  metadata?: Metadata;
  default?:
    | string
    | number
    | boolean
    | JsonValue[]
    | {
        [k: string]: JsonValue;
      }
    | null;
  value_schema: JsonSchemaValue;
  kept?: KeptMessage | null;
  resident?: ResidentMessage | null;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "JsonSchemaValue".
 */
export interface JsonSchemaValue {
  [k: string]: JsonValue;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "KeptMessage".
 */
export interface KeptMessage {
  survives: Survives;
  may_lose: MayLose;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "ResidentMessage".
 */
export interface ResidentMessage {
  last: Last;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "MethodMessage".
 */
export interface MethodMessage {
  name: Name2;
  parameters: Parameters;
  return_type: ReturnType;
  description?: Description3;
  docstring?: Docstring1;
  explanation?: Explanation1;
  returns?: Returns;
  raises?: Raises;
  return_schema: JsonSchemaValue;
  irreversible?: Irreversible;
  modifies?: Modifies;
  caller?: ParameterMessage | null;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "ParameterMessage".
 */
export interface ParameterMessage {
  name: Name3;
  type: Type1;
  kind: Kind;
  required: Required;
  description?: Description2;
  default?:
    | string
    | number
    | boolean
    | JsonValue[]
    | {
        [k: string]: JsonValue;
      }
    | null;
  metadata?: Metadata1;
  value_schema: JsonSchemaValue;
  options_from?: OptionsFrom;
}
/**
 * 命令说明里写下的一种拒绝：异常名（没写时为 null）与那一条的原文。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "RaisedMessage".
 */
export interface RaisedMessage {
  type: Type2;
  description: Description4;
}
export interface SchemaDefinitions {
  [k: string]: JsonSchemaValue;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "ErrorMessage".
 */
export interface ErrorMessage {
  identifier: Identifier;
  message: Message;
  arguments: Arguments;
  data: Data;
  phase: Phase;
  executed: Executed;
  committed: Committed;
}
export interface Data {
  [k: string]: JsonValue;
}
/**
 * 一份观察里的一项对象事件：``snapshot`` 与 ``update`` 带帧，``closed`` 与 ``removed`` 只带身份与一生。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "ObjectEventMessage".
 */
export interface ObjectEventMessage {
  object_id: ObjectId1;
  life: LifeMessage;
  frame?: Frame;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "SnapshotMessage".
 */
export interface SnapshotMessage {
  version: Version;
  state: State;
  unavailable: Unavailable;
  cold: Cold1;
}
export interface State {
  [k: string]: JsonValue;
}
export interface Unavailable {
  [k: string]: string;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "UpdateMessage".
 */
export interface UpdateMessage {
  since: Since;
  version: Version1;
  operations: Operations;
  unavailable?: Unavailable1;
  cold?: Cold2;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "WriteOperationMessage".
 */
export interface WriteOperationMessage {
  operation: Operation;
  path: Path;
  value: JsonValue;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "RemoveOperationMessage".
 */
export interface RemoveOperationMessage {
  operation: Operation1;
  path: Path1;
}
/**
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "ResultMessage".
 */
export interface ResultMessage {
  object_id: ObjectId2;
  value: JsonValue;
  snapshot: SnapshotMessage;
  update: UpdateMessage;
}
/**
 * ``POST /commands`` 的回答：只有这次命令的业务值。完整提交由 ``POST /commands/result`` 交付（ResultMessage）。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "ValueMessage".
 */
export interface ValueMessage {
  value: JsonValue;
}
/**
 * 客户端手里一个对象的哪一生、哪一版：断线重连以后，服务端从这一版接上（:ref:`暂停恢复与断线重连`）。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "WatchCursor".
 */
export interface WatchCursor {
  runtime: Runtime1;
  order: Order1;
  version: Version2;
}
/**
 * 服务端对一份声明的回答：声明照样生效，``absent`` 列出其中要新加入、此刻却没有打开的身份。
 *
 * 它们没有进组，同一份声明里的其余身份照常拿到基线；页面让持有它们的条目说“没有打开”（:ref:`声明里有的身份没有打开`）。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "WatchDeclared".
 */
export interface WatchDeclared {
  absent: Absent;
}
/**
 * 观察流的第一项事件 ``opened``：这份观察的身份，声明请求以它找到观察。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "WatchOpenedMessage".
 */
export interface WatchOpenedMessage {
  watch: Watch;
}
/**
 * 一份观察的完整期望状态：看哪些对象，其中哪些暂停，看不看目录。
 *
 * 客户端每次发出完整声明，服务端与当前状态比较后加入、移除、暂停与恢复；
 * 重复同一份声明没有额外作用，断线重连后再声明一次即可。
 * ``directory`` 为真时，目录也走这条观察流（``directory`` 事件，:ref:`目录在同一份观察里`）。
 *
 * ``since`` 说的是客户端手里有什么，不是期望的状态：只在把这个身份新加进组里时用，一生相同、近期增量接得上，
 * 就从那一版接上，交一份追赶更新，否则交基线；已经在组里的身份不看它（:ref:`暂停恢复与断线重连`）。
 *
 * This interface was referenced by `HypermorphMessages`'s JSON-Schema
 * via the `definition` "WatchedObjects".
 */
export interface WatchedObjects {
  objects: Objects;
  paused?: Paused;
  directory?: Directory;
  since?: Since1;
}
export interface Since1 {
  [k: string]: WatchCursor;
}
