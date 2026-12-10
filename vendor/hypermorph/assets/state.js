// state/commands.js
var RemoteCommandError = class extends Error {
  constructor(envelope, response) {
    super(envelope.message);
    this.name = "RemoteCommandError";
    Object.assign(this, envelope);
    this.diagnostics = { status: response.status, url: response.url };
  }
};
var CommandResultUnknownError = class extends Error {
  constructor(message, options) {
    super(message, options);
    this.name = "CommandResultUnknownError";
    this.executed = null;
    this.committed = null;
  }
};
var PublicValueError = class extends TypeError {
  constructor(message, options) {
    super(message, options);
    this.name = "PublicValueError";
    this.phase = "input";
    this.executed = false;
    this.committed = false;
  }
};
async function errorEnvelope(response) {
  if (!(response.headers?.get("content-type") ?? "").includes("application/json")) return null;
  try {
    return (await response.json())?.error ?? null;
  } catch {
    return null;
  }
}
function encodeCommand(objectId, name, values, caller) {
  const given = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== void 0));
  try {
    const declared = caller === null || caller === void 0 ? {} : { caller };
    return JSON.stringify({ object_id: objectId, name, values: given, ...declared }, (_key, value) => {
      if (["undefined", "function", "symbol", "bigint"].includes(typeof value) || typeof value === "number" && !Number.isFinite(value)) {
        throw new TypeError("command arguments require JSON values");
      }
      return value;
    });
  } catch (error) {
    throw new PublicValueError("command arguments cannot be encoded", { cause: error });
  }
}
async function postCommand(request, options) {
  return sendCommand("/commands", request, options);
}
async function postCommandResult(request, options) {
  return sendCommand("/commands/result", request, options);
}
async function sendCommand(path, { objectId, name, values = {} }, { baseUrl = "", fetch: send = globalThis.fetch, signal, caller = null } = {}) {
  const body = encodeCommand(objectId, name, values, caller);
  let response;
  try {
    response = await send(`${baseUrl}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body,
      ...signal === void 0 ? {} : { signal }
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new CommandResultUnknownError("command response is unknown", { cause: error });
  }
  if (!response.ok) {
    const envelope = await errorEnvelope(response);
    if (envelope !== null) throw new RemoteCommandError(envelope, response);
    throw new CommandResultUnknownError(`command response is unknown: HTTP ${response.status} without an error envelope`);
  }
  try {
    return await response.json();
  } catch (error) {
    throw new CommandResultUnknownError("command response is unknown", { cause: error });
  }
}
async function invokeCommand(objectId, name, values = {}, options = {}) {
  return postCommand({ objectId, name, values }, options);
}

// state/retry.js
var RETRY_FIRST = 50;
var RETRY_LONGEST = 2e3;
function nextRetryDelay(delay) {
  return Math.min(delay * 2, RETRY_LONGEST);
}

// state/watch.js
var UNWATCHED = Object.freeze({ snapshot: null, status: "unwatched", frame: null, failure: null, life: null });
var EMPTY = JSON.stringify({ objects: [], paused: [] });
var EMPTY_DECLARATION = Object.freeze({ objects: Object.freeze([]), paused: Object.freeze([]), directory: false });
function openObjectWatch({
  baseUrl = "",
  EventSource: Source = globalThis.EventSource,
  fetch: send = globalThis.fetch
} = {}) {
  const holders = /* @__PURE__ */ new Map();
  const progress = /* @__PURE__ */ new Map();
  const views = /* @__PURE__ */ new Map();
  const listeners = /* @__PURE__ */ new Set();
  let directoryHolders = 0;
  let directory = null;
  let directoryIncluded = false;
  let identity = null;
  let sent = EMPTY;
  let groupGeneration = 0;
  let sending = false;
  let scheduled = false;
  let finished = false;
  let failure = null;
  let retryTimer = null;
  let retryDelay = RETRY_FIRST;
  let declared = EMPTY_DECLARATION;
  let declaredText = EMPTY;
  let source = null;
  let reconnectTimer = null;
  let reconnectDelay = RETRY_FIRST;
  function notify() {
    for (const listener of listeners) listener();
  }
  function refresh(objectId) {
    const holds = holders.get(objectId);
    if (holds === void 0) {
      views.delete(objectId);
      return;
    }
    const state = progress.get(objectId);
    const paused = [...holds].every((holder) => holder.paused);
    const status = state.closed ? "closed" : state.absent ? "absent" : state.failure !== null ? "failed" : paused ? "paused" : state.live ? "live" : "connecting";
    views.set(objectId, Object.freeze({ snapshot: state.snapshot, status, frame: state.frame, failure: state.failure, life: state.life }));
  }
  function prune(group) {
    for (const objectId of progress.keys()) {
      if (!holders.has(objectId) && !group.includes(objectId)) progress.delete(objectId);
    }
  }
  function accept(body, absent) {
    const declared2 = JSON.parse(body);
    const missing = new Set(absent);
    for (const objectId of declared2.objects) {
      const state = progress.get(objectId);
      if (state !== void 0) state.resume = false;
    }
    for (const objectId of missing) {
      const state = progress.get(objectId);
      if (state === void 0 || state.closed || state.reheld) continue;
      state.absent = true;
      refresh(objectId);
    }
    const objects = declared2.objects.filter((objectId) => !missing.has(objectId));
    const paused = declared2.paused.filter((objectId) => !missing.has(objectId));
    prune(objects);
    return JSON.stringify(declared2.directory ? { objects, paused, directory: true } : { objects, paused });
  }
  function declarationText() {
    const objects = [];
    const paused = [];
    for (const [objectId, holds] of holders) {
      const state = progress.get(objectId);
      if (state.closed || state.absent) continue;
      objects.push(objectId);
      if ([...holds].every((holder) => holder.paused)) paused.push(objectId);
    }
    return JSON.stringify(directoryHolders > 0 ? { objects, paused, directory: true } : { objects, paused });
  }
  function prepareDeclaration(body) {
    const declared2 = JSON.parse(body);
    const objects = new Set(declared2.objects);
    const since = /* @__PURE__ */ Object.create(null);
    for (const [objectId, state] of progress) {
      state.reheld = false;
      if (!objects.has(objectId)) {
        state.resume = false;
      } else if (state.resume) {
        since[objectId] = { runtime: state.life.runtime, order: state.life.order, version: state.snapshot.version };
      }
    }
    return Object.keys(since).length === 0 ? body : JSON.stringify({ ...declared2, since });
  }
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    queueMicrotask(() => {
      scheduled = false;
      flush();
    });
  }
  async function flush() {
    if (identity === null || sending || finished || retryTimer !== null) return;
    const body = declarationText();
    if (body === sent) return;
    const target = identity;
    const generation = groupGeneration;
    const includesDirectory = directoryHolders > 0;
    sending = true;
    let outcome;
    try {
      outcome = await declare(target, prepareDeclaration(body));
    } finally {
      sending = false;
    }
    if (finished) return;
    if (outcome.transient !== void 0) {
      if (identity === target) directoryIncluded = null;
      setFailure(outcome.transient);
      if (identity === target) {
        sent = null;
        retry();
        return;
      }
    } else if (outcome.error?.identifier?.endsWith("WatchNotFoundError")) {
      retryDelay = RETRY_FIRST;
      if (identity === target) {
        identity = null;
        notify();
      }
    } else {
      retryDelay = RETRY_FIRST;
      if (identity === target) {
        if (outcome.error === null) {
          directoryIncluded = includesDirectory;
          if (!includesDirectory) directory = null;
          if (groupGeneration === generation) sent = accept(body, outcome.absent);
          notify();
        } else if (groupGeneration === generation) {
          sent = body;
        }
      }
      setFailure(outcome.error === null ? null : { status: outcome.status, error: outcome.error });
    }
    flush();
  }
  async function declare(target, body) {
    let response;
    try {
      response = await send(`${baseUrl}/objects/watch/${encodeURIComponent(target)}`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body
      });
      if (response.ok) {
        const absent = (await response.json())?.absent;
        if (!Array.isArray(absent) || !absent.every((objectId) => typeof objectId === "string")) {
          throw new TypeError("watch declaration response must contain an absent array of strings");
        }
        return { status: response.status, error: null, absent };
      }
    } catch (error2) {
      return { transient: { status: 0, error: String(error2) } };
    }
    const error = await errorEnvelope(response);
    if (error === null) {
      return { transient: { status: response.status, error: `HTTP ${response.status} without an error envelope` } };
    }
    return { status: response.status, error };
  }
  function retry() {
    retryTimer = setTimeout(() => {
      retryTimer = null;
      flush();
    }, retryDelay);
    retryDelay = nextRetryDelay(retryDelay);
  }
  function cancelRetry() {
    if (retryTimer !== null) clearTimeout(retryTimer);
    retryTimer = null;
    retryDelay = RETRY_FIRST;
  }
  function setFailure(next) {
    if (failure === null && next === null) return;
    failure = next;
    notify();
  }
  function onObjectEvent(event) {
    let decoded;
    try {
      decoded = decodeObjectEvent(event.type, event.data);
    } catch (error) {
      const reason = `unreadable ${event.type} event: ${error}`;
      for (const [objectId, state2] of progress) {
        if (state2.closed) continue;
        state2.failure = reason;
        state2.resume = false;
        refresh(objectId);
      }
      notify();
      return;
    }
    const state = progress.get(decoded.objectId);
    if (state === void 0) return;
    const other = state.life !== null && !sameLife(state.life, decoded.life);
    if (state.closed && other) return;
    if ("frame" in decoded) {
      if (state.failure !== null && decoded.frame.kind !== "snapshot") return;
      try {
        if (other && decoded.frame.kind !== "snapshot") throw new Error("an update of another life of the same identity");
        state.snapshot = applyFrame(state.snapshot, decoded.frame);
      } catch (error) {
        state.failure = String(error);
        state.resume = false;
        refresh(decoded.objectId);
        notify();
        return;
      }
      if (decoded.frame.kind === "snapshot") state.life = decoded.life;
      state.frame = decoded.frame;
      state.failure = null;
      state.live = true;
    } else if (other) {
      return;
    } else if (decoded.end === "closed") {
      state.closed = true;
      state.resume = false;
      groupGeneration += 1;
      sent = null;
      schedule();
    } else {
      state.resume = false;
      state.snapshot = null;
      state.frame = null;
      state.failure = null;
      state.live = false;
      state.life = null;
    }
    refresh(decoded.objectId);
    notify();
  }
  function onDirectory(event) {
    if (identity === null || !sending && directoryIncluded === false) return;
    try {
      directory = Object.freeze(JSON.parse(event.data).map((descriptor) => Object.freeze(descriptor)));
    } catch {
      return;
    }
    notify();
  }
  function connect() {
    source = new Source(`${baseUrl}/objects/watch`);
    source.addEventListener("opened", (event) => {
      identity = JSON.parse(event.data).watch;
      reconnectDelay = RETRY_FIRST;
      sent = EMPTY;
      directoryIncluded = false;
      directory = null;
      cancelRetry();
      prune([]);
      for (const [objectId, state] of progress) {
        state.resume = state.snapshot !== null && state.failure === null && !state.closed && !state.absent;
        if (!state.absent) continue;
        state.absent = false;
        refresh(objectId);
      }
      schedule();
      notify();
    });
    for (const name of ["snapshot", "update", "closed", "removed"]) {
      source.addEventListener(name, onObjectEvent);
    }
    source.addEventListener("directory", onDirectory);
    source.addEventListener("ended", () => {
      finished = true;
      cancelRetry();
      source.close();
      for (const [objectId, state] of progress) {
        state.closed = true;
        state.resume = false;
        refresh(objectId);
      }
      notify();
    });
    source.onerror = () => {
      if (finished) return;
      if (source.readyState === Source.CLOSED) {
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          connect();
        }, reconnectDelay);
        reconnectDelay = nextRetryDelay(reconnectDelay);
      }
      identity = null;
      directory = null;
      cancelRetry();
      for (const [objectId, state] of progress) {
        state.live = false;
        state.frame = null;
        refresh(objectId);
      }
      notify();
    };
  }
  connect();
  function hold(objectId, { paused = false } = {}) {
    const holder = { paused };
    if (!holders.has(objectId)) {
      holders.set(objectId, /* @__PURE__ */ new Set());
      if (!progress.has(objectId)) {
        progress.set(objectId, { snapshot: null, live: false, closed: finished, absent: false, reheld: false, resume: false, frame: null, failure: null, life: null });
      } else {
        progress.get(objectId).reheld = true;
      }
    }
    holders.get(objectId).add(holder);
    let released = false;
    const change = () => {
      if (released) return;
      refresh(objectId);
      schedule();
      notify();
    };
    change();
    return {
      objectId,
      pause() {
        holder.paused = true;
        change();
      },
      resume() {
        holder.paused = false;
        change();
      },
      release() {
        if (released) return;
        released = true;
        const holds = holders.get(objectId);
        holds.delete(holder);
        if (holds.size === 0) {
          holders.delete(objectId);
          if (!finished && (progress.get(objectId)?.closed || progress.get(objectId)?.absent)) progress.delete(objectId);
        }
        refresh(objectId);
        schedule();
        notify();
      }
    };
  }
  return {
    hold,
    holdDirectory() {
      directoryHolders += 1;
      let released = false;
      schedule();
      notify();
      return {
        release() {
          if (released) return;
          released = true;
          directoryHolders -= 1;
          schedule();
          notify();
        }
      };
    },
    read: (objectId) => views.get(objectId) ?? UNWATCHED,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    close() {
      finished = true;
      if (reconnectTimer !== null) clearTimeout(reconnectTimer);
      cancelRetry();
      source.close();
      listeners.clear();
    },
    get failure() {
      return failure;
    },
    get directory() {
      return directoryHolders > 0 ? directory : null;
    },
    get declaration() {
      const text = declarationText();
      if (text !== declaredText) {
        const { objects, paused, directory: watching = false } = JSON.parse(text);
        declared = Object.freeze({ objects: Object.freeze(objects), paused: Object.freeze(paused), directory: watching });
        declaredText = text;
      }
      return declared;
    },
    get connection() {
      if (finished) return "ended";
      return identity === null ? "connecting" : "open";
    }
  };
}

// state/descriptors.js
var UNDESCRIBED = Object.freeze({ descriptor: null, failure: null });
function belongs(view, life) {
  const own2 = view.descriptor?.life ?? null;
  return life === null || own2 === null || sameLife(own2, life);
}
function openDescriptorCache({ baseUrl = "", fetch: send = globalThis.fetch } = {}) {
  const entries = /* @__PURE__ */ new Map();
  const listeners = /* @__PURE__ */ new Set();
  function notify() {
    for (const listener of listeners) listener();
  }
  async function request(objectId, entry) {
    let view;
    let transient = false;
    try {
      const response = await send(`${baseUrl}/object/descriptor?${new URLSearchParams({ object_id: objectId })}`);
      if (response.ok) {
        view = Object.freeze({ descriptor: await response.json(), failure: null });
      } else {
        const error = await errorEnvelope(response);
        transient = error === null;
        view = Object.freeze({ descriptor: null, failure: { status: response.status, error: error ?? `HTTP ${response.status}` } });
      }
    } catch (error) {
      transient = true;
      view = Object.freeze({ descriptor: null, failure: { status: 0, error: String(error) } });
    }
    if (entries.get(objectId) !== entry) return;
    entry.request = null;
    entry.view = view;
    if (transient) {
      entry.timer = setTimeout(() => {
        entry.timer = null;
        start(objectId, entry);
      }, entry.delay);
      entry.delay = nextRetryDelay(entry.delay);
    } else {
      entry.delay = RETRY_FIRST;
    }
    notify();
  }
  function start(objectId, entry) {
    entry.request = request(objectId, entry);
  }
  function evictLater(objectId, entry) {
    queueMicrotask(() => {
      if (entry.holders !== 0 || entries.get(objectId) !== entry) return;
      if (entry.timer !== null) clearTimeout(entry.timer);
      entries.delete(objectId);
      notify();
    });
  }
  return {
    /** 持有一个身份的描述：第一次持有时请求；返回的 release 只生效一次。 */
    hold(objectId) {
      let entry = entries.get(objectId);
      if (entry === void 0) {
        entry = { holders: 0, request: null, timer: null, delay: RETRY_FIRST, view: UNDESCRIBED };
        entries.set(objectId, entry);
        start(objectId, entry);
      }
      entry.holders += 1;
      let released = false;
      return {
        release() {
          if (released) return;
          released = true;
          entry.holders -= 1;
          if (entry.holders === 0) evictLater(objectId, entry);
        }
      };
    },
    /** 被持有、没有请求在途、也没有在等退避重取，而手里没有描述或描述不是 ``life`` 那一生时再取一次；其余情况什么都不做。 */
    retry(objectId, life = null) {
      const entry = entries.get(objectId);
      if (entry === void 0 || entry.request !== null || entry.timer !== null) return;
      if (entry.view.descriptor !== null && belongs(entry.view, life)) return;
      start(objectId, entry);
    },
    /** 此刻的条目 ``{descriptor, failure}``；内容不变时是同一个对象。没有持有、或描述不是 ``life`` 那一生时两者都是 null。 */
    read(objectId, life = null) {
      const view = entries.get(objectId)?.view ?? UNDESCRIBED;
      return belongs(view, life) ? view : UNDESCRIBED;
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    }
  };
}

// state/content.js
function contentUrl(content, { baseUrl = "" } = {}) {
  return `${baseUrl}/content/${content.sha256}?type=${encodeURIComponent(content.media_type)}`;
}
function uploadContent(file, { baseUrl = "", onProgress, signal, XMLHttpRequest: Request = globalThis.XMLHttpRequest } = {}) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("upload aborted", "AbortError"));
      return;
    }
    const request = new Request();
    const url = `${baseUrl}/content`;
    request.open("POST", url);
    request.setRequestHeader("content-type", file.type || "application/octet-stream");
    if (onProgress) request.upload.onprogress = (event) => onProgress({ loaded: event.loaded, total: event.total });
    const abort = () => request.abort();
    signal?.addEventListener("abort", abort, { once: true });
    const settle = (outcome) => {
      signal?.removeEventListener("abort", abort);
      outcome();
    };
    request.onload = () => settle(() => {
      const answer = parse(request.responseText);
      if (request.status >= 200 && request.status < 300 && answer !== null) resolve(answer);
      else if (answer?.error) reject(new RemoteCommandError(answer.error, { status: request.status, url }));
      else reject(new CommandResultUnknownError(`upload response is unknown: HTTP ${request.status} without an error envelope`));
    });
    request.onerror = () => settle(() => reject(new CommandResultUnknownError("upload response is unknown")));
    request.onabort = () => settle(() => reject(new DOMException("upload aborted", "AbortError")));
    request.send(file);
  });
}
function parse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

// state/index.js
var ABSENT = /* @__PURE__ */ Symbol("absent");
var ARRAY_INDEX = /^(0|[1-9][0-9]*)$/;
function frozen(value) {
  if (Array.isArray(value)) return Object.freeze(value.map(frozen));
  if (value !== null && typeof value === "object") {
    return Object.freeze(Object.fromEntries(Object.entries(value).map(([key, child]) => [key, frozen(child)])));
  }
  return value;
}
function shared(value) {
  return Object.isFrozen(value) ? value : frozen(value);
}
function parse2(path) {
  if (typeof path !== "string" || !path.startsWith("/")) throw new TypeError(`invalid state path: ${path}`);
  return path.slice(1).split("/").map((part) => part.replaceAll("~1", "/").replaceAll("~0", "~"));
}
function index(array, key, { end = false } = {}) {
  if (end && key === "-") return array.length;
  if (!ARRAY_INDEX.test(key)) throw new TypeError(`invalid array index ${key}`);
  const position = Number(key);
  if (position > array.length || !end && position === array.length) throw new RangeError(`array index ${key} out of range`);
  return position;
}
function read(node, key) {
  if (Array.isArray(node)) {
    if (!ARRAY_INDEX.test(key)) return ABSENT;
    const position = Number(key);
    return position < node.length ? node[position] : ABSENT;
  }
  return Object.hasOwn(node, key) ? node[key] : ABSENT;
}
function put(node, key, value) {
  if (key === "__proto__") Object.defineProperty(node, key, { value, enumerable: true, writable: true, configurable: true });
  else node[key] = value;
}
function write(node, key, value) {
  if (Array.isArray(node)) node[index(node, key)] = value;
  else put(node, key, value);
}
function add(node, key, value) {
  if (Array.isArray(node)) node.splice(index(node, key, { end: true }), 0, value);
  else put(node, key, value);
}
function drop(node, key) {
  if (Array.isArray(node)) node.splice(index(node, key), 1);
  else delete node[key];
}
function container(value, path) {
  if (value === null || typeof value !== "object") throw new TypeError(`cannot descend through ${path}`);
  return value;
}
function own(owned, node) {
  if (owned.has(node)) return node;
  const copy = Array.isArray(node) ? node.slice() : { ...node };
  owned.add(copy);
  return copy;
}
function parent(owned, state, parts, create) {
  let node = state;
  for (let depth = 0; depth < parts.length - 1; depth += 1) {
    const key = parts[depth];
    const child = read(node, key);
    if (child === ABSENT || child === null) {
      if (!create) throw new Error(`missing state path /${parts.slice(0, depth + 1).join("/")}`);
      const fresh = {};
      owned.add(fresh);
      add(node, key, fresh);
      node = fresh;
    } else {
      const copy = own(owned, container(child, "/" + parts.slice(0, depth + 1).join("/")));
      if (copy !== child) write(node, key, copy);
      node = copy;
    }
  }
  return node;
}
function operate(owned, state, operation) {
  const parts = parse2(operation.path);
  const kind = operation.operation;
  const key = parts.at(-1);
  if (kind === "set" || kind === "replace") {
    const value = frozen(operation.value);
    const node = parent(owned, state, parts, true);
    if (kind === "set") return add(node, key, value);
    if (Array.isArray(node) && key === "-") throw new TypeError(`replace cannot target ${operation.path}`);
    return read(node, key) === ABSENT ? add(node, key, value) : write(node, key, value);
  }
  if (kind === "remove") {
    const node = parent(owned, state, parts, false);
    if (read(node, key) === ABSENT) throw new Error(`missing state path ${operation.path}`);
    return drop(node, key);
  }
  if (kind === "append") {
    const node = parent(owned, state, parts, false);
    const current = read(node, key);
    if (typeof current === "string" && typeof operation.value === "string") return write(node, key, current + operation.value);
    if (Array.isArray(current)) {
      const list = own(owned, current);
      list.push(frozen(operation.value));
      if (list !== current) write(node, key, list);
      return;
    }
    if (current === ABSENT) throw new Error(`missing state path ${operation.path}`);
    throw new TypeError(`append requires a string or list at ${operation.path}`);
  }
  throw new Error(`unsupported state operation ${kind}`);
}
function applyUpdate(snapshot, update) {
  let state = shared(snapshot.state);
  if (update.operations.length > 0) {
    const owned = /* @__PURE__ */ new Set();
    state = own(owned, state);
    for (const operation of update.operations) operate(owned, state, operation);
    for (const node of owned) Object.freeze(node);
  }
  return Object.freeze({
    version: update.version,
    state,
    unavailable: shared(update.unavailable ?? snapshot.unavailable),
    cold: update.cold ?? snapshot.cold ?? false
  });
}
function decodeEvent(event, data) {
  if (event !== "snapshot" && event !== "update") return null;
  return { kind: event, value: JSON.parse(data) };
}
function decodeObjectEvent(event, data) {
  if (event === "closed" || event === "removed") {
    const value2 = JSON.parse(data);
    return { objectId: objectIdOf(event, value2), life: lifeOf(event, value2), end: event };
  }
  if (event !== "snapshot" && event !== "update") return null;
  const value = JSON.parse(data);
  const objectId = objectIdOf(event, value);
  const life = lifeOf(event, value);
  if (value.frame === null || typeof value.frame !== "object") throw new TypeError(`${event} event without a frame`);
  return { objectId, life, frame: { kind: event, value: value.frame } };
}
function objectIdOf(event, value) {
  if (typeof value?.object_id !== "string") throw new TypeError(`${event} event without an object_id`);
  return value.object_id;
}
function lifeOf(event, value) {
  const life = value?.life;
  if (typeof life?.runtime !== "string" || !Number.isInteger(life?.order)) throw new TypeError(`${event} event without a life`);
  return Object.freeze({ runtime: life.runtime, order: life.order });
}
function sameLife(a, b) {
  return a !== null && b !== null && a.runtime === b.runtime && a.order === b.order;
}
function applyFrame(current, frame) {
  if (frame.kind === "snapshot") {
    const { version: version2, state, unavailable, cold } = frame.value;
    return Object.freeze({ version: version2, state: shared(state), unavailable: shared(unavailable ?? {}), cold: cold ?? false });
  }
  if (current === null) throw new Error("received a state update before the initial snapshot");
  const { since, version } = frame.value;
  if (since !== current.version) {
    throw new Error(`update from version ${since} to ${version} does not follow version ${current.version}`);
  }
  if (since > version) {
    throw new Error(`update from version ${since} to ${version} goes backwards`);
  }
  return applyUpdate(current, frame.value);
}
export {
  CommandResultUnknownError,
  PublicValueError,
  RemoteCommandError,
  applyFrame,
  applyUpdate,
  contentUrl,
  decodeEvent,
  decodeObjectEvent,
  errorEnvelope,
  invokeCommand,
  openDescriptorCache,
  openObjectWatch,
  postCommand,
  postCommandResult,
  sameLife,
  uploadContent
};
