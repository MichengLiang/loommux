import type {
  Content, DescriptorMessage, ErrorMessage, LifeMessage, ResultMessage, SnapshotMessage, UpdateMessage, ValueMessage,
} from "../protocol.js";
export type {
  SnapshotMessage as Snapshot, UpdateMessage as StateUpdate,
 ResultMessage as CommandResult, ValueMessage as CommandValue,
  DescriptorMessage as ObjectDescriptor, LifeMessage as ObjectLife,
  Content,
} from "../protocol.js";
export type ObservationFrame =
  | { kind: "snapshot"; value: SnapshotMessage }
  | { kind: "update"; value: UpdateMessage };
type Snapshot = SnapshotMessage;
export type StateOperation = UpdateMessage["operations"][number];
type StateUpdate = UpdateMessage;
export declare function applyUpdate(snapshot: Snapshot, update: StateUpdate): Snapshot;
export declare function decodeEvent(event: string, data: string): ObservationFrame | null;
/** 一份观察里的一项对象事件：对象这一生的帧，或者它在这份观察里结束的原因。 */
export type ObjectEvent =
  | { objectId: string; life: LifeMessage; frame: ObservationFrame }
  | { objectId: string; life: LifeMessage; end: "closed" | "removed" };
/** 不是帧或结束的事件为 null；载荷不是 JSON、认不出对象身份或一生、帧事件没有帧时抛出。 */
export declare function decodeObjectEvent(event: string, data: string): ObjectEvent | null;
/** 两个一生是不是同一个：同一个 Runtime 的标记、同一个次序；任一为 null 时为 false。 */
export declare function sameLife(a: LifeMessage | null, b: LifeMessage | null): boolean;
export declare function applyFrame(current: Snapshot | null, frame: ObservationFrame): Snapshot;
/** 服务端以错误信封拒绝的命令；信封的字段原样在错误上，``message`` 是领域给出的原因。 */
export declare class RemoteCommandError extends Error {
  readonly identifier: string;
  readonly phase: string;
  readonly arguments: unknown[];
  readonly data: Record<string, unknown>;
  readonly executed: boolean;
  readonly committed: boolean;
  readonly diagnostics: { status: number; url: string };
}
/** 回答没有到达（网络失败、不是信封的错误响应、读不出的响应体）：命令可能已经执行。 */
export declare class CommandResultUnknownError extends Error {
  readonly executed: null;
  readonly committed: null;
}
/** 参数不是 JSON 值，在发出之前拒绝。 */
export declare class PublicValueError extends TypeError {
  readonly phase: "input";
  readonly executed: false;
  readonly committed: false;
}
export interface CommandOptions {
  /** 服务地址；省略时同源。 */
  baseUrl?: string;
  fetch?: (input: string, init?: RequestInit) => Promise<Response>;
  signal?: AbortSignal;
  /** 这条连接或这一页背后是谁；每条命令带着它。 */
  caller?: string | null;
}
/**
 * 按参数名给值的一条命令，进入 ``POST /commands`` 或 ``POST /commands/result``：服务端照描述排成位置与关键字参数。
 * 可变位置参数给数组、可变关键字参数给对象；值为 undefined 的键不发出（省略）。
 */
export interface CommandRequest {
  objectId: string;
  name: string;
  values?: Record<string, unknown>;
}
/** ``POST /commands``：只交回业务值 ``{value}``；这次提交的整份状态不过线。 */
export declare function postCommand(request: CommandRequest, options?: CommandOptions): Promise<ValueMessage>;
/** ``POST /commands/result``：同一份请求与错误，交回完整提交。 */
export declare function postCommandResult(request: CommandRequest, options?: CommandOptions): Promise<ResultMessage>;
/** 错误响应里服务端写下的 ``error``（领域原因在它的 ``message``）；不是 JSON 信封时为 ``null``。读取响应体。 */
export declare function errorEnvelope(response: Response): Promise<ErrorMessage | null>;
/** 按参数名调用一条命令，交回业务值 ``{value}``；``postCommand({objectId, name, values})`` 的简写。 */
export declare function invokeCommand(
  objectId: string,
  name: string,
  values?: Record<string, unknown>,
  options?: CommandOptions,
): Promise<ValueMessage>;
/**
 * 页面看到的一个对象：没有持有者时是 unwatched，暂停时保留最后的 snapshot；一帧应用不上时是
 * failed，等服务端交来新的基线；声明以后服务端说它此刻没有打开时是 absent，要再问就释放再持有。
 */
export type WatchStatus = "unwatched" | "connecting" | "live" | "paused" | "failed" | "closed" | "absent";
export interface WatchEntry {
  readonly snapshot: Snapshot | null;
  readonly status: WatchStatus;
  /** 最近应用的那一帧，不是历史。尚未应用帧，或断线后尚未应用新连接的追赶更新或基线时为 null。 */
  readonly frame: ObservationFrame | null;
  /** 最近一帧应用不上的原因；新的基线应用以后为 null。 */
  readonly failure: string | null;
  /**
   * 最近一份基线属于这个身份的哪一生；还没有基线时为 null。结束的条目停在它那一生的最终状态，同一身份
   * 另一生的帧不写进来；还开着的条目接上了另一生的基线（断线期间关了又开），这里随之改变。
   */
  readonly life: LifeMessage | null;
}
/** 一个持有者对一个对象的兴趣；释放以后的 pause 与 resume 没有作用。 */
export interface WatchHold {
  readonly objectId: string;
  pause(): void;
  resume(): void;
  release(): void;
}
/** 最近一次被拒的声明；下一次被接受的声明清除它。 */
export interface WatchFailure {
  status: number;
  error: unknown;
}
/** 页面此刻的完整期望状态；已经关闭的对象不在其中。声明在途或尚未发出时，服务端稍后到达同一状态。 */
export interface WatchDeclaration {
  readonly objects: readonly string[];
  readonly paused: readonly string[];
  /** 这一页有没有人持有目录。 */
  readonly directory: boolean;
}
/** 这一页唯一的流：connecting 在等 opened（包括断线重连），open 已有观察身份，ended 服务端结束或页面关闭。 */
export type WatchConnection = "connecting" | "open" | "ended";
/** 一位目录持有者；释放以后再释放没有作用。 */
export interface DirectoryHold {
  release(): void;
}
export interface ObjectWatch {
  hold(objectId: string, options?: { paused?: boolean }): WatchHold;
  /** 持有目录：有持有者时声明带 ``directory``，目录的变化经这条流到达。 */
  holdDirectory(): DirectoryHold;
  read(objectId: string): WatchEntry;
  subscribe(listener: () => void): () => void;
  close(): void;
  readonly failure: WatchFailure | null;
  /** 内容不变时是同一个对象。 */
  readonly declaration: WatchDeclaration;
  readonly connection: WatchConnection;
  /**
   * 此刻开着的对象的描述（带着各自的一生），按身份排序。没人持有或没有收到值时是 null。
   * 留着的值直到服务端确认移出目录或断线才清掉；同一轮释放再持有可读到同一个对象。
   */
  readonly directory: readonly DescriptorMessage[] | null;
}
export interface ObjectWatchOptions {
  baseUrl?: string;
  EventSource?: typeof EventSource;
  fetch?: typeof fetch;
}
export declare function openObjectWatch(options?: ObjectWatchOptions): ObjectWatch;
/** 一个身份此刻的描述；还没有取到或最近一次失败时 descriptor 是 null。内容不变时是同一个对象。 */
export interface DescriptorEntry {
  readonly descriptor: DescriptorMessage | null;
  /** 最近一次请求的失败：网络失败 status 为 0，error 是错误信封里的 error 或一段说明。 */
  readonly failure: { status: number; error: unknown } | null;
}
export interface DescriptorHold {
  release(): void;
}
/**
 * 页面里对象的描述：只记住成功的那份，最后一个持有者释放的那一拍过完时丢掉，同一拍里又持有就留着。描述属于一生：
 * ``retry`` 与 ``read`` 带上条目此刻的一生时，描述的一生与它不同就算没有描述（服务被硬杀后同一份观察接上了新的一生）；
 * ``life`` 为 null 时不比较。
 */
export interface DescriptorCache {
  hold(objectId: string): DescriptorHold;
  /**
   * 被持有、没有请求在途、也没有在等退避重取，而手里没有描述或描述不是 ``life`` 那一生时再取一次；用于服务端以信封
   * 拒绝之后情况变了、或条目接上了新的一生的时候。
   */
  retry(objectId: string, life?: LifeMessage | null): void;
  read(objectId: string, life?: LifeMessage | null): DescriptorEntry;
  subscribe(listener: () => void): () => void;
}
export declare function openDescriptorCache(options?: { baseUrl?: string; fetch?: typeof fetch }): DescriptorCache;
/** 一份内容的地址 ``${baseUrl}/content/${sha256}?type=…``；类型照值里的 ``media_type`` 写。 */
export declare function contentUrl(content: Content, options?: { baseUrl?: string }): string;
export interface UploadOptions {
  baseUrl?: string;
  /** 随上传推进被调用。 */
  onProgress?: (progress: { loaded: number; total: number }) => void;
  /** 中止时以 AbortError 拒绝。 */
  signal?: AbortSignal;
  XMLHttpRequest?: typeof XMLHttpRequest;
}
/**
 * 把文件送进服务的内容仓（``POST /content``\ ），交回它的引用，再把引用交给命令。同样的字节交回同一个引用；
 * 回答没有到达是 CommandResultUnknownError，可以放心重传；服务端以信封拒绝是 RemoteCommandError。
 */
export declare function uploadContent(file: Blob, options?: UploadOptions): Promise<Content>;
