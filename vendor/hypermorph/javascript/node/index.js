/**
 * Node 的 HTTP/SSE 适配器，提供对象句柄、命令和状态观察。
 *
 * fetch 提供响应流，eventsource-parser 解析 SSE，@hypermorph/state 物化状态。
 * 命令的请求、错误信封与三种失败来自 @hypermorph/state，浏览器页面用的是同一份。
 * 网络和协议失败交给调用方；再次建立观察时从完整 Snapshot 开始。
 */

import { EventSourceParserStream } from "eventsource-parser/stream";
import {
  RemoteCommandError, applyFrame, decodeEvent, errorEnvelope, postCommand, postCommandResult,
} from "@hypermorph/state";

export { CommandResultUnknownError, PublicValueError, RemoteCommandError } from "@hypermorph/state";

/**
 * 观察的连接在对象结束之前断了：流结束时没有收到 ``closed``，或读到一半传输失败（``cause`` 是原错误）。
 * 对象与 Runtime 可能都还在（例如服务端局部停止了它的传输）；再次观察从完整 Snapshot 开始。
 */
export class ObservationLostError extends Error {
  constructor(message, options) {
    super(message, options);
    this.name = "ObservationLostError";
  }
}

async function expectJson(response) {
  if (!response.ok) {
    const envelope = await errorEnvelope(response);
    if (envelope !== null) throw new RemoteCommandError(envelope, response);
    // 不是信封的错误响应（网关的错误页、纯文本）：正文还没读过，原样附上。
    throw new Error(`Hypermorph HTTP ${response.status}: ${await response.text().catch(() => "")}`);
  }
  return response.json();
}

/**
 * 读一条 SSE 响应：``read`` 把一个事件读成交付的一项（不交付时为 null），``end`` 是说“结束了”的那个事件。
 * 没有它的 EOF 是传输结束（服务端停了传输、网络断了），对象与 Runtime 可能都还在。
 */
async function* responseEvents(response, signal, { end, read, endedEarly }) {
  if (!response.ok) {
    throw new Error(`Hypermorph SSE ${response.status}: ${await response.text()}`);
  }
  if (!response.body) throw new Error("Hypermorph SSE response has no body");
  const events = response.body
    .pipeThrough(new TextDecoderStream())
    .pipeThrough(new EventSourceParserStream());
  // 手动迭代，才分得开“读不到下一块”（传输断了）与“读到的事件解不开”（协议错误，原样抛出）。
  // 迭代器在提前结束时 return，取消上游，break 不遗留长连接。
  const iterator = events[Symbol.asyncIterator]();
  let drained = false;
  try {
    for (;;) {
      let next;
      try {
        next = await iterator.next();
      } catch (error) {
        drained = true;
        // 主动中止（客户端关闭、调用方的 signal）由调用方认作结束，原样交回。
        if (signal?.aborted || error?.name === "AbortError") throw error;
        throw new ObservationLostError(`the ${endedEarly.what} broke off before ${endedEarly.until}`, { cause: error });
      }
      if (next.done) {
        drained = true;
        break;
      }
      const event = next.value;
      if (event.event === end) return;
      const item = read(event.event ?? "message", event.data);
      if (item !== null) yield item;
    }
  } finally {
    if (!drained) await iterator.return?.();
  }
  // 当作正常结束，就把“连接断了”说成了“对象关了”（或“Runtime 结束了”）。
  throw new ObservationLostError(`the ${endedEarly.what} ended before ${endedEarly.until}`);
}

const FRAMES = { end: "closed", read: decodeEvent, endedEarly: { what: "observation stream", until: "the object closed" } };
const DIRECTORY = {
  end: "ended",
  read: (event, data) => (event === "directory" ? JSON.parse(data) : null),
  endedEarly: { what: "directory stream", until: "the Runtime closed" },
};

/**
 * 一条观察：读者的 signal、客户端关闭与这次观察自己的中止合在一起；主动中止认作结束，别的失败原样交回。
 */
async function* observing(client, path, { signal } = {}, kind) {
  const observation = new AbortController();
  const combined = AbortSignal.any([observation.signal, client.signal, signal].filter(Boolean));
  try {
    const response = await client.fetch(path, { headers: { accept: "text/event-stream" }, signal: combined });
    yield* responseEvents(response, combined, kind);
  } catch (error) {
    // 只把实际的中止错误视为 EOF；同时发生的关闭不能抹掉网络或协议失败。
    if (!combined.aborted || (error !== combined.reason && error?.name !== "AbortError")) {
      throw error;
    }
  } finally {
    observation.abort();
  }
}

function isPlainObject(value) {
  if (value === null || typeof value !== "object") return false;
  const prototype = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

function objectPath(endpoint, objectId) {
  // URLSearchParams 把业务身份作为数据编码，不把斜线或 fragment 当作路由语法。
  return `/object/${endpoint}?${new URLSearchParams({ object_id: objectId })}`;
}

// 句柄自己用的值以 Symbol 为键。Proxy 把句柄上没有的字符串名字当作命令，字符串键的内部字段
// 会遮蔽同名的命令（Hypermorph#009）；#private 字段也不行：命令方法经 Proxy 调用，this 是代理，
// 读私有字段会抛 TypeError。
const CLIENT = Symbol("client");
const COMMANDS = Symbol("commands");

export class ObjectHandle {
  constructor(client, descriptor) {
    this[CLIENT] = client;
    this.descriptor = descriptor;
    this.objectId = descriptor.object_id;
    this[COMMANDS] = new Set(descriptor.commands.map((command) => command.name));
  }

  async snapshot() {
    return this[CLIENT].request(objectPath("snapshot", this.objectId));
  }

  /**
   * 按参数名调用：最多一个实参，是 ``{参数名: 值}`` 的对象，原样作为信封的 ``values`` 发出，由服务端排位。
   * 按位置传在这里拒绝：命令插进一个参数以后，后面的值会悄悄落进别的参数。
   * 交回完整提交（``POST /commands/result``）；句柄上的命令方法只要业务值，走 ``POST /commands``。
   */
  async invoke(name, ...given) {
    return send(this, name, byName(this, name, given), postCommandResult);
  }

  async *frames(options = {}) {
    yield* observing(this[CLIENT], objectPath("watch", this.objectId), options, FRAMES);
  }

  async *states(options = {}) {
    let current = null;
    for await (const frame of this.frames(options)) {
      current = applyFrame(current, frame);
      yield current;
    }
  }
}

/**
 * ``invoke`` 与命令方法的调用约定：最多一个 ``{参数名: 值}`` 对象。值怎样排成位置与关键字参数由服务端定
 * （名字不在参数表里、空位没有默认值，服务端以 400 拒绝）；这里只挡住按位置的调用。
 */
function byName(handle, name, given) {
  if (!handle[COMMANDS].has(name)) throw new Error(`${name} is not a public command of ${handle.objectId}`);
  const [values = {}] = given;
  if (given.length > 1 || !isPlainObject(values)) {
    throw new TypeError(`${name} takes one object of arguments by name`);
  }
  return values;
}

// 模块函数而不是句柄的方法：句柄上字符串名字的成员会遮蔽同名的命令（Hypermorph#009）。
function send(handle, name, values, post) {
  // 客户端的 fetch 补上服务地址与关闭信号；调用者属于这条连接（见 Caller）。
  return post(
    { objectId: handle.objectId, name, values },
    { fetch: (path, options) => handle[CLIENT].fetch(path, options), caller: handle[CLIENT].caller },
  );
}

/**
 * 命令不能用的名字：Proxy 先找句柄自己（实例字段、ObjectHandle 与 Object.prototype 上的成员），
 * 同名的命令到不了；``then`` 被 Proxy 挡下，否则 ``await get()`` 会把句柄当作 thenable，
 * TypeScript 也不让 await 带 ``then`` 方法的值（TS1320）。清单从运行时的句柄推出，
 * ``build.mjs`` 把它写成 ``handle-members.json``，Python 的 TypeScript 生成器据此拒绝同名命令。
 */
export function handleMemberNames() {
  const names = new Set(["then"]);
  for (let layer = new ObjectHandle(null, { object_id: "", commands: [] }); layer !== null; layer = Object.getPrototypeOf(layer)) {
    for (const name of Object.getOwnPropertyNames(layer)) names.add(name);
  }
  return [...names].sort();
}

function handleProxy(handle) {
  return new Proxy(handle, {
    get(target, property, receiver) {
      if (typeof property !== "string" || property in target) {
        return Reflect.get(target, property, receiver);
      }
      // Promise 会读取 then 来识别 thenable，动态命令不能劫持 await get()。
      if (property === "then") return undefined;
      if (target[COMMANDS].has(property)) {
        return async (...given) => (await send(target, property, byName(target, property, given), postCommand)).value;
      }
      return undefined;
    },
    ownKeys(target) {
      return [...new Set([...Reflect.ownKeys(target), ...target[COMMANDS]])];
    },
    getOwnPropertyDescriptor(target, property) {
      return Reflect.getOwnPropertyDescriptor(target, property)
        ?? (target[COMMANDS].has(property) && property !== "then"
          ? { configurable: true, enumerable: true }
          : undefined);
    },
  });
}

export class NodeClient {
  constructor(baseUrl, { fetchImpl = globalThis.fetch, caller = null } = {}) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.fetchImpl = fetchImpl.bind(globalThis);
    this.caller = caller;
    this.shutdown = new AbortController();
  }

  get signal() {
    return this.shutdown.signal;
  }

  close() {
    this.shutdown.abort();
  }

  fetch(path, options = {}) {
    if (this.signal.aborted) throw new Error("NodeClient is closed");
    const signal = options.signal
      ? AbortSignal.any([this.signal, options.signal])
      : this.signal;
    return this.fetchImpl(`${this.baseUrl}${path}`, { ...options, signal });
  }

  async request(path, options = {}) {
    return expectJson(await this.fetch(path, options));
  }

  async get(objectId, { asType } = {}) {
    const descriptor = await this.request(objectPath("descriptor", objectId));
    // 契约的规范化只在 Python（clients/contracts.py 的 contract_id）：服务端把标识放进描述，
    // 生成的句柄带着生成时的标识，这里只比较两个字符串。
    if (asType && asType.contract !== descriptor.contract) {
      throw new TypeError(`${objectId} does not match the application contract`);
    }
    return handleProxy(new ObjectHandle(this, descriptor));
  }

  async objects() {
    const descriptors = await this.request("/objects");
    return descriptors.map((descriptor) => handleProxy(new ObjectHandle(this, descriptor)));
  }

  /**
   * 观察目录（``GET /objects/directory``）：先是此刻开着的对象的描述，之后每次有对象打开或结束；每份按身份排序，
   * 各带一生。服务端的 Runtime 结束时（``ended``）正常结束；连接在那之前断了是 ObservationLostError。
   */
  async *directory(options = {}) {
    yield* observing(this, "/objects/directory", options, DIRECTORY);
  }
}
