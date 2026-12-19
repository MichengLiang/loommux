import type { DescriptorMessage, JsonValue, LifeMessage, SnapshotMessage, WriteOperationMessage, RemoveOperationMessage } from "../protocol.js";

/** 一份线上的状态操作：set、append、replace 或 remove。 */
export type Operation = WriteOperationMessage | RemoveOperationMessage;
/** 此刻不能执行的命令到原因的表。 */
export type Unavailable = Record<string, string>;

/** 领域声明过的拒绝：命令的处理函数里抛它，页面读到一份错误信封；这条命令的改动不提交。 */
export declare class Refusal extends Error {
  constructor(
    message: string,
    options?: { identifier?: string; status?: number; phase?: string; data?: Record<string, JsonValue>; executed?: boolean; committed?: boolean },
  );
  readonly identifier: string;
  readonly status: number;
  readonly phase: string;
  readonly data: Record<string, JsonValue>;
  readonly executed: boolean;
  readonly committed: boolean;
}

/** 一条命令的处理函数：交回业务值；里面对 object 的 set、update、guard 合成这一条命令的一次提交。 */
export type Handler<S> = (
  values: Record<string, JsonValue>,
  context: { caller: string | null; object: Stage<S> },
) => JsonValue | void | Promise<JsonValue | void>;

/** 一个开着的对象：用例经它改状态、登记命令的回答、关掉它。 */
export interface Stage<S = Record<string, JsonValue>> {
  readonly objectId: string;
  readonly life: LifeMessage;
  readonly snapshot: SnapshotMessage;
  readonly state: S;
  /** 下一版：给出的顶层字段整份换掉（replace），像 Python 里的赋值。 */
  set(patch: Partial<S>, options?: { unavailable?: Unavailable; cold?: boolean }): void;
  /** 原样的操作，像 self.state 的操作。 */
  update(operations: Operation[], options?: { unavailable?: Unavailable; cold?: boolean }): void;
  /** 只换不可用表的一次提交。 */
  guard(unavailable: Unavailable): void;
  /** 这条命令怎样回答。没有登记的命令、处理函数抛出 Refusal 以外的错误，都回 500，记进 world.unanswered。 */
  on(command: string, handler: Handler<S>): Stage<S>;
  /** 这一生结束：观察它的流收到最终状态与 closed。同一个身份之后可以再 open，是新的一生。 */
  close(): void;
}

/** 页面按过的一条命令。 */
export interface Call {
  objectId: string;
  name: string;
  values: Record<string, JsonValue>;
  caller: string | null;
}

export interface World {
  /** 开一个对象：descriptor 是类的描述（身份与一生为空，ProjectionSpec 的 descriptors= 写出的那一份）。 */
  open<S = Record<string, JsonValue>>(
    objectId: string,
    descriptor: DescriptorMessage,
    options?: { state?: Partial<S>; unavailable?: Unavailable; cold?: boolean },
  ): Stage<S>;
  /** 这个身份此刻开着的那一生；没有开着时为 undefined。 */
  object<S = Record<string, JsonValue>>(objectId: string): Stage<S> | undefined;
  /** Web 标准的 fetch：协议的全部回答。服务不在时像连不上那样拒绝（TypeError）。 */
  fetch(input: string | URL | Request, init?: RequestInit): Promise<Response>;
  /** 读这个世界的进程内 EventSource：与 fetch 一起交给 openObjectWatch。 */
  readonly EventSource: typeof EventSource;
  /** 服务在不在：end() 与 kill() 以后不在，start() 以后在。 */
  readonly up: boolean;
  /** 此刻这个 Runtime 的标记，一生的 runtime。 */
  readonly runtime: string;
  /** 此刻开着的观察流有几条。 */
  readonly streams: number;
  readonly calls: Call[];
  readonly declarations: { objects: string[]; paused?: string[]; directory?: boolean; since?: Record<string, unknown> }[];
  /** 世界没有回答好的请求：不回答的路径（"GET /路径"）、没有登记回答的命令（"command 身份.名字"）、处理函数自己出了错的命令。 */
  readonly unanswered: string[];
  /** 传输断了，没有终止事件：对象都还在，页面自己重连续接。 */
  cut(): void;
  /** Runtime 结束：各对象交最终状态与 closed，最后 ended；之后服务不在，直到 start()。 */
  end(): void;
  /** 服务被硬杀：流断、没有 ended，对象随这个 Runtime 没了；之后服务不在，直到 start()。 */
  kill(): void;
  /** 一个新的 Runtime：新的标记，一生从头数，没有对象。 */
  start(): void;
}

/** 一个世界，每条用例一份。runtime 是一生的标记的前缀，标记依次是 <runtime>-1、<runtime>-2…… */
export declare function openWorld(options?: { runtime?: string }): World;
