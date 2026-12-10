/**
 * 完整视图和领域更新的应用。
 *
 * 结构共享并冻结：一份更新只复制被改动路径上的祖先容器，没改动的子树与上一帧是同一个引用，结果整棵深冻结。
 * 成本因此跟着改动走，不跟着状态大小走（Hypermorph#001：整份复制时十万条每帧约 80 ms）。冻结是隔离的办法，不是
 * 附带的限制：同一份 snapshot 交给一个对象的全部持有者（openObjectWatch 的每张卡片、Node 的 states()），页面改了
 * 它就改到别的持有者与下一帧的输入；冻结把这种悄悄改坏变成当场 TypeError，谁都改不到别人手里的值。
 *
 * 一份更新里每个容器只复制一次，帧末再整体冻结：追赶更新把几千次提交的操作装在一帧里（Hypermorph 的
 * “追赶更新是一帧”），逐条复制路径上的祖先时，一万个键的映射接五千条要七秒，每个容器复制一次只要两毫秒。
 * 这一帧自己复制出来的容器记在 owned 里，可以就地改；别的都是上一帧交出的冻结值，只能复制。
 *
 * 这一层自己写，没有用 Immer、Mutative 或 fast-json-patch：页面拿到的是普通原型的对象，``__proto__``、
 * ``constructor``、空键都是普通数据键。Immer 要整棵改成无原型对象或丢掉 ``__proto__``，Mutative 直接拒绝它，
 * 沿路径读写的补丁库会读到继承来的 ``constructor``、写 ``__proto__`` 时改掉原型。所以写键一律用“定义”
 * （对象展开、计算属性、Object.fromEntries），判断存在用 Object.hasOwn。
 *
 * 路径语义与 Python 的 apply_update（jsonpatch）一致：两端按同一个 wire 合同应用操作。数组下标是无前导零的十进制；
 * add 允许下标等于长度，“-” 表示末尾；replace 与 remove 要求下标存在，replace 指向数组的 “-” 是错误；set 与
 * replace 的父位置缺失或为 null 时建出空 mapping（数组里就是插入）。服务端不会发出越界的操作，万一出现，抛错比
 * 悄悄改坏状态诚实。
 *
 * 不可用表与状态同属一个版本：更新带着表时整张替换，省略时沿用当前视图的表。
 */

// 冻结的输入视为本模块交出的值（整棵深冻结），直接共享；没有冻结的输入先冻结复制一次。不用模块级的 WeakSet
// 记产地：页面里若装进了两份 @hypermorph/state，一份交出的值在另一份眼里成了外来输入，每帧都整份复制，悄悄
// 退回 O(N)。
const ABSENT = Symbol("absent");
const ARRAY_INDEX = /^(0|[1-9][0-9]*)$/;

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
function parse(path) {
  if (typeof path !== "string" || !path.startsWith("/")) throw new TypeError(`invalid state path: ${path}`);
  return path.slice(1).split("/").map((part) => part.replaceAll("~1", "/").replaceAll("~0", "~"));
}
function index(array, key, { end = false } = {}) {
  if (end && key === "-") return array.length;
  if (!ARRAY_INDEX.test(key)) throw new TypeError(`invalid array index ${key}`);
  const position = Number(key);
  if (position > array.length || (!end && position === array.length)) throw new RangeError(`array index ${key} out of range`);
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
// 对象展开把 __proto__ 这样的自有键照数据复制；写键时赋值会对 __proto__ 调用继承来的 setter、改掉原型，所以它用定义。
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
// 这一帧的复制：每个容器至多复制一次，之后就地改它；帧末 applyUpdate 冻结它们。
function own(owned, node) {
  if (owned.has(node)) return node;
  const copy = Array.isArray(node) ? node.slice() : { ...node };
  owned.add(copy);
  return copy;
}
// 沿路径走到叶子所在的容器，路上每一层换成这一帧自己的副本。create 为真时（set、replace）缺失或为 null 的父位置
// 以 add 建出空 mapping，与 Python 的 _prepare_parent 相同。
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
  const parts = parse(operation.path);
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
export function applyUpdate(snapshot, update) {
  let state = shared(snapshot.state);
  if (update.operations.length > 0) {
    const owned = new Set();
    state = own(owned, state);
    for (const operation of update.operations) operate(owned, state, operation);
    // 子树要么是上一帧交出的冻结值，要么是操作的载荷（frozen 过），要么在 owned 里：冻结 owned 就是整棵深冻结。
    for (const node of owned) Object.freeze(node);
  }
  return Object.freeze({
    version: update.version,
    state,
    unavailable: shared(update.unavailable ?? snapshot.unavailable),
    cold: update.cold ?? snapshot.cold ?? false,
  });
}
export function decodeEvent(event, data) {
  if (event !== "snapshot" && event !== "update") return null;
  return { kind: event, value: JSON.parse(data) };
}
// 一份观察里的对象事件：帧的事件名与单对象流相同，载荷多一层对象身份；
// closed 与 removed 只有身份，名字是服务端 WatchEnd 的值。
// 认不出身份的载荷拒绝：当作已释放对象的帧丢掉，读者就不知道自己丢了一帧。
// 每一项还带着它属于这个身份的哪一生（Hypermorph 的“同一个身份，先后几生”）：同一身份关了又开时，读者凭它分清
// 旧对象的收尾与新对象的帧。认不出一生同样拒绝。
export function decodeObjectEvent(event, data) {
  if (event === "closed" || event === "removed") {
    const value = JSON.parse(data);
    return { objectId: objectIdOf(event, value), life: lifeOf(event, value), end: event };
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
/** 两个一生是不是同一个：同一个 Runtime 的标记、同一个次序。 */
export function sameLife(a, b) {
  return a !== null && b !== null && a.runtime === b.runtime && a.order === b.order;
}
export function applyFrame(current, frame) {
  if (frame.kind === "snapshot") {
    const { version, state, unavailable, cold } = frame.value;
    return Object.freeze({ version, state: shared(state), unavailable: shared(unavailable ?? {}), cold: cold ?? false });
  }
  if (current === null) throw new Error("received a state update before the initial snapshot");
  const { since, version } = frame.value;
  // 不管手里的快照来自本连接还是断线前，错把接不上的更新应用上去都会让状态与服务端分开。
  // 衔接是流的性质，所以在帧这一层检查，applyUpdate 不查（与 Python 的 apply_frame 同一条）。
  if (since !== current.version) {
    throw new Error(`update from version ${since} to ${version} does not follow version ${current.version}`);
  }
  if (since > version) {
    throw new Error(`update from version ${since} to ${version} goes backwards`);
  }
  return applyUpdate(current, frame.value);
}
export { openObjectWatch } from "./watch.js";
export { openDescriptorCache } from "./descriptors.js";
export { contentUrl, uploadContent } from "./content.js";
export {
  CommandResultUnknownError, PublicValueError, RemoteCommandError, errorEnvelope, invokeCommand, postCommand,
  postCommandResult,
} from "./commands.js";
