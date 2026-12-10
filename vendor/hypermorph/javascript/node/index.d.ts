import type {
  Snapshot, ObservationFrame, CommandResult, ObjectDescriptor,
} from "@hypermorph/state";

export type ObservationOptions = { signal?: AbortSignal };

/** 一个版本的公开面：状态、此刻不能执行的命令及原因，与领域的 ``@cold`` 判断此刻冷不冷。 */
export type View<State> = { version: number; state: State; unavailable: Snapshot["unavailable"]; cold: Snapshot["cold"] };

export { RemoteCommandError, CommandResultUnknownError, PublicValueError } from "@hypermorph/state";

/**
 * 观察的连接在对象结束之前断了：流结束时没有收到 ``closed``，或读到一半传输失败（``cause`` 是原错误）；
 * 对象与 Runtime 可能都还在。
 */
export declare class ObservationLostError extends Error {
  constructor(message?: string, options?: ErrorOptions);
}

export type HandleContract<H> = {
  /** 生成时领域类的契约标识；``get`` 与线上描述的 ``contract`` 比较。 */
  readonly contract: string;
  readonly handle?: H;
};

export declare class ObjectHandle<State = Snapshot["state"]> {
  constructor(client: NodeClient, descriptor: ObjectDescriptor);
  readonly descriptor: ObjectDescriptor;
  readonly objectId: string;
  snapshot(): Promise<View<State>>;
  /** 按参数名调用：``values`` 的键是参数名，由服务端照描述排位；交回完整提交（``POST /commands/result``），命令方法只交回业务值。 */
  invoke(name: string, values?: Record<string, unknown>): Promise<CommandResult>;
  frames(options?: ObservationOptions): AsyncGenerator<ObservationFrame>;
  states(options?: ObservationOptions): AsyncGenerator<View<State>>;
  [name: string]: unknown;
}

/**
 * 命令不能用的名字：句柄自己的成员（含 Object.prototype 上的）与 ``then``。同名的命令被遮蔽，
 * 只能经 ``invoke`` 调用；TypeScript 生成器拒绝这样的领域类。
 */
export declare function handleMemberNames(): string[];

export declare class NodeClient {
  constructor(baseUrl: string, options?: { fetchImpl?: typeof fetch; caller?: string | null });
  readonly signal: AbortSignal;
  /** 这条连接背后是谁；每条命令带着它，声明了调用者参数的命令据此署名。 */
  readonly caller: string | null;
  close(): void;
  objects(): Promise<ObjectHandle[]>;
  /**
   * 观察目录：先是此刻开着的对象的描述，之后每次有对象打开或结束；每份按身份排序，各带一生（``life``）。
   * 服务端的 Runtime 结束时正常结束；连接在那之前断了抛 ObservationLostError。
   */
  directory(options?: ObservationOptions): AsyncGenerator<ObjectDescriptor[]>;
  get(objectId: string): Promise<ObjectHandle>;
  get<H extends ObjectHandle<unknown>>(
    objectId: string, options: { asType: HandleContract<H> },
  ): Promise<H>;
}
