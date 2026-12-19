/**
 * 对象协议的假后端：一个“世界”（Hypermorph 的 docs/explanation/fake-backend.rst）。
 *
 * 用例说后端此刻有什么、接着发生了什么，世界照协议把它说成线上的话。它只有一张脸：Web 标准的 fetch（Request 进、
 * Response 出，观察流是一个不结束的 text/event-stream 的 Response）。浏览器经 serve.js 的 node:http 拿到它；
 * 不开浏览器的逻辑测试经 world.EventSource（source.js）拿到它。两张脸读的是同一份线上的话，与真服务器的一致只证一次。
 *
 * 只用 Web 标准与包内相对导入的 @hypermorph/state（applyUpdate）：应用经符号链接或拷贝拿到的 javascript/ 里没有
 * node_modules。这个文件不导入 node: 模块，进程内的那张脸在别的运行环境里也用得上。
 *
 * 世界替服务器做的只有协议规定服务器必须做的；对象的状态怎样变、命令怎样回答，由用例说（世界没有领域）。
 */
import { applyUpdate } from "../state/index.js";
import { eventSourceOf } from "./source.js";

const ORIGIN = "http://world.invalid";
const encoder = new TextEncoder();

/** 领域声明过的拒绝：命令的处理函数里抛它，页面读到的是一份错误信封（缺省 422、execution，与 public_errors 同）。 */
export class Refusal extends Error {
  constructor(message, { identifier = "world.Refusal", status = 422, phase = "execution", data = {}, executed = true, committed = false } = {}) {
    super(message);
    Object.assign(this, { identifier, status, phase, data, executed, committed });
  }
}

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}
function refuse(status, identifier, message, { phase = "admission", data = {}, executed = false, committed = false } = {}) {
  return json(status, { detail: message, error: { identifier, message, arguments: [message], data, phase, executed, committed } });
}
const LIFECYCLE = "hypermorph.runtime.lifecycle";
const pointer = (name) => `/${name.replaceAll("~", "~0").replaceAll("/", "~1")}`;
const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

export function openWorld({ runtime = "world" } = {}) {
  let generation = 1;
  let mark = `${runtime}-1`;
  let order = 0;
  let up = true;
  let watchCount = 0;
  const objects = new Map(); // 身份 -> 这个 Runtime 里此刻开着的那一生
  const watches = new Map(); // 观察身份 -> 一条流
  const contents = new Map(); // sha256 -> {bytes, type}
  const calls = [];
  const declarations = [];
  const unanswered = [];

  const describe = (record) => ({ ...record.descriptor, object_id: record.id, life: record.life });
  const directory = () => [...objects.values()].sort((a, b) => byId(a.id, b.id)).map(describe);
  const head = (record) => ({ object_id: record.id, life: record.life });

  function say(watch, event, data) {
    if (!watch.over) watch.controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
  }
  function publishDirectory() {
    for (const watch of watches.values()) if (watch.directory) say(watch, "directory", directory());
  }
  function deliver(watch, record, frameEvent, frame) {
    const member = watch.group.get(record.id);
    say(watch, frameEvent, { ...head(record), frame });
    member.seen = frame.version;
  }
  // 读者手里是 seen 那一版：接得上就交那一份更新，交过的就不交，别的交基线。基线在协议里总是合法的回答。
  function catchUp(watch, record, seen) {
    if (seen === record.snapshot.version) return null;
    if (record.lastUpdate !== null && record.lastUpdate.since === seen) return ["update", record.lastUpdate];
    return ["snapshot", record.snapshot];
  }

  // ---- 用例的词：后端此刻有什么 ----
  function open(objectId, descriptor, { state = {}, unavailable = {}, cold = false } = {}) {
    if (!up) throw new Error("the service is down: world.start() first");
    if (objects.has(objectId)) throw new Error(`${objectId} is already open`);
    if (descriptor.object_id !== null || descriptor.life !== null) throw new Error("open takes a class descriptor (object_id and life null), as the projection writes it");
    const fields = new Map(descriptor.fields.map((field) => [field.name, field]));
    const commands = new Set(descriptor.commands.map((command) => command.name));
    for (const name of Object.keys(state)) if (!fields.has(name)) throw new Error(`${descriptor.qualname} has no field ${name}`);
    for (const name of Object.keys(unavailable)) if (!commands.has(name)) throw new Error(`${descriptor.qualname} has no command ${name}`);
    const initial = {};
    for (const field of descriptor.fields) {
      if (Object.hasOwn(state, field.name)) initial[field.name] = state[field.name];
      else if (Object.hasOwn(field, "default")) initial[field.name] = field.default;
      else throw new Error(`${descriptor.qualname}.${field.name} has no default: give it a value`);
    }
    const record = {
      id: objectId, descriptor, life: Object.freeze({ runtime: mark, order: ++order }), handlers: new Map(), lastUpdate: null,
      snapshot: applyUpdate({ version: 0, state: {}, unavailable: {}, cold }, { version: 0, operations: Object.entries(initial).map(([name, value]) => ({ operation: "set", path: pointer(name), value })), unavailable }),
      pending: null, // 命令的处理函数正在跑：这一次事务攒下的改动，跑完一起提交（一条命令一次提交）
    };
    objects.set(objectId, record);
    publishDirectory();

    function commit({ operations = [], unavailable: table, cold: chill }) {
      if (objects.get(objectId) !== record) throw new Error(`${objectId} is closed`);
      for (const name of Object.keys(table ?? {})) if (!commands.has(name)) throw new Error(`${descriptor.qualname} has no command ${name}`);
      if (record.pending !== null) {
        // 同一个事务里改过的，处理函数接着读得到，同 Python 里一条命令内的 self.<字段>；提交要等处理函数跑完。
        record.pending.working = applyUpdate(record.pending.working, { version: record.pending.working.version, operations, unavailable: table, cold: chill });
        record.pending.operations.push(...operations);
        if (table !== undefined) record.pending.unavailable = table;
        if (chill !== undefined) record.pending.cold = chill;
        return;
      }
      const since = record.snapshot.version;
      const frame = { since, version: since + 1, operations };
      if (table !== undefined) frame.unavailable = table;
      if (chill !== undefined) frame.cold = chill;
      record.snapshot = applyUpdate(record.snapshot, frame);
      record.lastUpdate = frame;
      for (const watch of watches.values()) {
        const member = watch.group.get(objectId);
        if (member === undefined || member.life !== record.life || member.paused) continue;
        deliver(watch, record, "update", frame);
      }
    }
    const stage = {
      objectId,
      get life() { return record.life; },
      get snapshot() { return record.pending?.working ?? record.snapshot; },
      get state() { return (record.pending?.working ?? record.snapshot).state; },
      /** 下一版：给出的顶层字段整份换掉（replace），像普通 Python 的 self.<字段> = …。 */
      set(patch, options = {}) {
        for (const name of Object.keys(patch)) if (!fields.has(name)) throw new Error(`${descriptor.qualname} has no field ${name}`);
        commit({ operations: Object.entries(patch).map(([name, value]) => ({ operation: "replace", path: pointer(name), value })), ...options });
      },
      /** 要看线上操作本身时（append、set、remove），原样的操作表，像 self.state 的操作。 */
      update(operations, options = {}) { commit({ operations, ...options }); },
      /** 只有不可用表变了的一次提交。 */
      guard(unavailable) { commit({ unavailable }); },
      /** 这条命令怎样回答。处理函数 (values, {caller, object}) 交回业务值；里面的 set、update 合成这条命令的一次提交；抛 Refusal 是领域的拒绝，改动不提交。 */
      on(name, handler) {
        if (!commands.has(name)) throw new Error(`${descriptor.qualname} has no command ${name}`);
        record.handlers.set(name, handler);
        return stage;
      },
      /** 这一生结束：观察它的流先收到最终 Snapshot 与 closed。同一身份之后可以再 open，是新的一生。 */
      close() {
        if (objects.get(objectId) !== record) return;
        objects.delete(objectId);
        publishDirectory();
        for (const watch of watches.values()) {
          const member = watch.group.get(objectId);
          if (member === undefined || member.life !== record.life) continue;
          say(watch, "snapshot", { ...head(record), frame: record.snapshot });
          say(watch, "closed", head(record));
          watch.group.delete(objectId);
        }
      },
    };
    record.stage = stage;
    return stage;
  }

  // ---- 协议：一条观察流 ----
  function watchStream() {
    let watch;
    const body = new ReadableStream({
      start(controller) {
        watch = { identity: `${mark}-watch-${++watchCount}`, controller, group: new Map(), directory: false, over: false };
        watches.set(watch.identity, watch);
        say(watch, "opened", { watch: watch.identity });
      },
      cancel() { leave(watch); },
    });
    return new Response(body, { status: 200, headers: { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-cache" } });
  }
  function leave(watch) {
    watch.over = true;
    watches.delete(watch.identity);
  }

  function declare(identity, text) {
    const watch = watches.get(identity);
    if (watch === undefined) return refuse(404, "hypermorph.http.application.WatchNotFoundError", `unknown watch ${identity}`);
    let declared = null;
    try { declared = JSON.parse(text); } catch { /* 不是 JSON，下面拒绝 */ }
    const strings = (value) => Array.isArray(value) && value.every((item) => typeof item === "string");
    const objectsOf = declared?.objects;
    if (declared === null || typeof declared !== "object" || Array.isArray(declared) || !strings(objectsOf) || !strings(declared.paused ?? [])
        || (declared.paused ?? []).some((id) => !objectsOf.includes(id))
        || Object.keys(declared.since ?? {}).some((id) => !objectsOf.includes(id))) {
      return refuse(400, "hypermorph.http.application.WatchDeclarationError", "watch declaration is invalid");
    }
    declarations.push(declared);
    const wanted = new Set(objectsOf);
    for (const [objectId, member] of [...watch.group]) {
      if (wanted.has(objectId)) continue;
      watch.group.delete(objectId);
      say(watch, "removed", { object_id: objectId, life: member.life });
    }
    const absent = [];
    for (const objectId of objectsOf) {
      if (watch.group.has(objectId)) continue;
      const record = objects.get(objectId);
      if (record === undefined) {
        absent.push(objectId);
        continue;
      }
      watch.group.set(objectId, { life: record.life, paused: false, seen: null });
      const cursor = declared.since?.[objectId];
      const sameLife = cursor !== undefined && cursor.runtime === record.life.runtime && cursor.order === record.life.order;
      const next = sameLife && cursor.version <= record.snapshot.version ? catchUp(watch, record, cursor.version) : ["snapshot", record.snapshot];
      if (next === null) deliver(watch, record, "update", { since: cursor.version, version: cursor.version, operations: [] });
      else deliver(watch, record, ...next);
    }
    if (declared.directory === true && !watch.directory) {
      watch.directory = true;
      say(watch, "directory", directory());
    } else if (declared.directory !== true) {
      watch.directory = false;
    }
    const paused = new Set(declared.paused ?? []);
    for (const [objectId, member] of watch.group) {
      const pausing = paused.has(objectId);
      if (member.paused && !pausing) {
        const record = objects.get(objectId);
        const next = record?.life === member.life ? catchUp(watch, record, member.seen) : null;
        if (next !== null) deliver(watch, record, ...next);
      }
      member.paused = pausing;
    }
    return json(200, { absent });
  }

  // ---- 协议：请求与回答 ----
  async function command(object_id, name, values, caller, full) {
    const record = objects.get(object_id);
    if (record === undefined) return refuse(404, `${LIFECYCLE}.ObjectNotFoundError`, `unknown object ID: ${object_id}`);
    const declared = record.descriptor.commands.find((command) => command.name === name);
    if (declared === undefined) return refuse(404, `${LIFECYCLE}.CommandNotFoundError`, `'${object_id}' does not expose command '${name}'`);
    // 只核对名字：参数表里没有的名字、没有默认值又没给的参数，与服务端同一个结论（400、admission）。值合不合注解不在这里判。
    const open = declared.parameters.some((parameter) => parameter.kind === "VAR_KEYWORD");
    for (const key of Object.keys(values)) {
      if (!open && !declared.parameters.some((parameter) => parameter.name === key)) return refuse(400, `${LIFECYCLE}.CommandArgumentsError`, `${name} has no parameter ${key}`);
    }
    for (const parameter of declared.parameters) {
      if (parameter.required && !Object.hasOwn(values, parameter.name)) return refuse(400, `${LIFECYCLE}.CommandArgumentsError`, `${name} misses parameter ${parameter.name}`);
    }
    const reason = record.snapshot.unavailable[name];
    if (reason !== undefined) return refuse(409, `${LIFECYCLE}.CommandUnavailableError`, reason, { data: { command: name, reason } });
    calls.push({ objectId: object_id, name, values, caller });
    const handler = record.handlers.get(name);
    if (handler === undefined) {
      unanswered.push(`command ${object_id}.${name}`);
      return refuse(500, "world.Unscripted", `the test did not say how ${object_id}.${name} answers: world.object(${JSON.stringify(object_id)}).on(${JSON.stringify(name)}, …)`, { phase: "execution", executed: true });
    }
    const before = record.snapshot.version;
    record.pending = { operations: [], unavailable: undefined, cold: undefined, working: record.snapshot };
    let value;
    try {
      value = (await handler(values, { caller, object: record.stage })) ?? null;
    } catch (error) {
      record.pending = null;
      if (error instanceof Refusal) return refuse(error.status, error.identifier, error.message, error);
      // 处理函数自己出了错（用例写错了）：照真服务器对领域没有声明过的错误那样回 500、事务回滚；真服务器的标识是
      // builtins.<Python 的异常类>，这里没有 Python 的类，写 world.<错误名>。记进 unanswered，夹具在用例结束时让它红：
      // 页面把 500 画成一条失败，用例若正好在测“失败的样子”，不记下就悄悄绿了。
      const message = error instanceof Error ? error.message : String(error);
      const kind = error instanceof Error ? error.name : "Error";
      unanswered.push(`command ${object_id}.${name} threw ${kind}: ${message}`);
      return refuse(500, `world.${kind}`, message, { phase: "execution", executed: true });
    }
    const transaction = record.pending;
    record.pending = null;
    if (transaction.operations.length > 0 || transaction.unavailable !== undefined || transaction.cold !== undefined) record.stage.update(transaction.operations, { unavailable: transaction.unavailable, cold: transaction.cold });
    if (!full) return json(200, { value });
    const update = record.snapshot.version === before ? { since: before, version: before, operations: [] } : record.lastUpdate;
    return json(200, { object_id, value, snapshot: record.snapshot, update });
  }

  async function answer(request) {
    const url = new URL(request.url, ORIGIN);
    const path = url.pathname;
    const method = request.method;
    const one = (objectId, reply) => {
      const record = objects.get(objectId);
      return record === undefined ? refuse(404, `${LIFECYCLE}.ObjectNotFoundError`, `unknown object ID: ${objectId}`) : json(200, reply(record));
    };
    if (method === "GET" && path === "/objects/watch") return watchStream();
    if (method === "PUT" && path.startsWith("/objects/watch/")) return declare(decodeURIComponent(path.slice("/objects/watch/".length)), await request.text());
    if (method === "GET" && path === "/objects") return json(200, directory());
    if (method === "GET" && path === "/object/descriptor") return one(url.searchParams.get("object_id"), describe);
    if (method === "GET" && path === "/object/snapshot") return one(url.searchParams.get("object_id"), (record) => record.snapshot);
    if (method === "POST" && (path === "/commands" || path === "/commands/result")) {
      const { object_id, name, values = {}, caller = null } = JSON.parse(await request.text());
      return command(object_id, name, values, caller, path === "/commands/result");
    }
    const routed = /^\/objects\/([^/]+)\/(snapshot|commands\/([^/]+))$/.exec(path);
    if (routed !== null && method === "GET" && routed[2] === "snapshot") return one(decodeURIComponent(routed[1]), (record) => record.snapshot);
    if (routed !== null && method === "POST" && routed[3] !== undefined) {
      const text = await request.text();
      return command(decodeURIComponent(routed[1]), decodeURIComponent(routed[3]), text === "" ? {} : JSON.parse(text), url.searchParams.get("caller"), false);
    }
    if (method === "POST" && path === "/content") {
      const bytes = new Uint8Array(await request.arrayBuffer());
      const sha256 = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
      const media_type = (request.headers.get("content-type") ?? "application/octet-stream").split(";")[0].trim();
      contents.set(sha256, bytes);
      return json(200, { sha256, size: bytes.length, media_type });
    }
    const content = /^\/content\/([0-9a-f]{64})$/.exec(path);
    if (method === "GET" && content !== null && contents.has(content[1])) {
      return new Response(contents.get(content[1]), { headers: { "content-type": url.searchParams.get("type") ?? "application/octet-stream" } });
    }
    unanswered.push(`${method} ${path}`);
    return new Response(`the world does not answer ${method} ${path}`, { status: 404, headers: { "content-type": "text/plain" } });
  }

  function cutStreams() {
    for (const watch of [...watches.values()]) {
      leave(watch);
      watch.controller.error(new Error("the stream was cut"));
    }
  }

  let source = null;
  const world = {
    open,
    /** 读这个世界的进程内 EventSource：与 world.fetch 一起交给 openObjectWatch。 */
    get EventSource() {
      source ??= eventSourceOf(world);
      return source;
    },
    object: (objectId) => objects.get(objectId)?.stage,
    /** Web 标准的 fetch：协议的全部回答。服务不在时像连不上那样拒绝（TypeError）。 */
    async fetch(input, init) {
      if (!up) throw new TypeError("fetch failed: the service is down");
      return answer(new Request(new URL(typeof input === "string" ? input : input.url, ORIGIN), init));
    },
    get up() { return up; },
    get runtime() { return mark; },
    get streams() { return watches.size; },
    calls,
    declarations,
    unanswered,
    /** 传输断了，没有终止事件（网络断了、服务停了这条传输）：对象都还在，浏览器自己重连。 */
    cut: cutStreams,
    /** Runtime 结束：每个对象交最终 Snapshot 与 closed，最后 ended；之后服务不在，直到 start()。 */
    end() {
      for (const record of [...objects.values()]) record.stage.close();
      for (const watch of [...watches.values()]) {
        say(watch, "ended", {});
        leave(watch);
        watch.controller.close();
      }
      up = false;
    },
    /** 服务被硬杀：流断、没有 ended，这个 Runtime 里的对象随它没了；之后服务不在，直到 start()。 */
    kill() {
      cutStreams();
      objects.clear();
      up = false;
    },
    /** 服务起来：一个新的 Runtime（新的标记，次序从头数），没有对象，由用例再 open。 */
    start() {
      if (up) throw new Error("the service is up: end() or kill() it first");
      generation += 1;
      mark = `${runtime}-${generation}`;
      order = 0;
      up = true;
    },
  };
  return world;
}
