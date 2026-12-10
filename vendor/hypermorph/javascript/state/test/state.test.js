import test from "node:test";
import assert from "node:assert/strict";
import { applyUpdate, applyFrame, decodeEvent, decodeObjectEvent } from "../index.js";

test("structural operations share untouched subtrees and freeze the result", () => {
  // 同一份 snapshot 交给一个对象的全部持有者：谁改了它就改到别人手里的值，所以结果冻结而不是交出可改的副本。
  const before = applyFrame(null, { kind: "snapshot", value: {
    version: 1, state: { text: "你好", items: ["甲"], meta: { old: true }, kept: { rows: [1, 2] } }, unavailable: {},
  } });
  const after = applyUpdate(before, {
    version: 2,
    operations: [
      { operation: "append", path: "/text", value: "，小亮" },
      { operation: "append", path: "/items", value: { label: "乙" } },
      { operation: "set", path: "/meta/a~1b/~0key", value: 3 },
      { operation: "remove", path: "/meta/old" },
    ],
  });
  assert.deepEqual(after.state, {
    text: "你好，小亮", items: ["甲", { label: "乙" }], meta: { "a/b": { "~key": 3 } }, kept: { rows: [1, 2] },
  });
  assert.throws(() => { after.state.items[1].label = "外部修改"; }, TypeError);
  assert.throws(() => { after.state.kept.rows.push(3); }, TypeError);
  assert.deepEqual(before.state, { text: "你好", items: ["甲"], meta: { old: true }, kept: { rows: [1, 2] } });
  assert.equal(after.state.kept, before.state.kept, "没改动的子树与上一帧是同一个引用");
});

test("an unfrozen input is copied once and left alone; the caller's update is not frozen", () => {
  const input = { version: 0, state: { items: { a: 1 } }, unavailable: {} };
  const value = { label: "乙" };
  const after = applyUpdate(input, { version: 1, operations: [{ operation: "set", path: "/items/b", value }] });
  assert.equal(Object.isFrozen(input.state), false);
  assert.equal(Object.isFrozen(value), false);
  assert.notEqual(after.state.items.b, value);
  value.label = "调用方改自己的值";
  assert.equal(after.state.items.b.label, "乙");
  assert.deepEqual(input.state, { items: { a: 1 } });
});

// 每条预期先用 Python 的 apply_update 跑出来再写进来：两端按同一个 wire 合同应用操作。null 表示两端都拒绝。
const BOUNDARIES = [
  ["set __proto__", { m: { a: 1 } }, { operation: "set", path: "/m/__proto__", value: 5 }, '{"m":{"a":1,"__proto__":5}}'],
  ["replace missing constructor", { m: { a: 1 } }, { operation: "replace", path: "/m/constructor", value: 5 }, '{"m":{"a":1,"constructor":5}}'],
  ["replace existing toString", { m: { toString: 1 } }, { operation: "replace", path: "/m/toString", value: 2 }, '{"m":{"toString":2}}'],
  ["remove __proto__", '{"m":{"__proto__":1,"a":2}}', { operation: "remove", path: "/m/__proto__" }, '{"m":{"a":2}}'],
  ["remove missing constructor", { m: { a: 1 } }, { operation: "remove", path: "/m/constructor" }, null],
  ["append under __proto__", '{"m":{"__proto__":"x"}}', { operation: "append", path: "/m/__proto__", value: "y" }, '{"m":{"__proto__":"xy"}}'],
  ["set empty key", { m: {} }, { operation: "set", path: "/m/", value: 1 }, '{"m":{"":1}}'],
  ["set inserts at an index", { l: [1, 2] }, { operation: "set", path: "/l/1", value: 9 }, '{"l":[1,9,2]}'],
  ["set at length", { l: [1, 2] }, { operation: "set", path: "/l/2", value: 9 }, '{"l":[1,2,9]}'],
  ["set dash", { l: [1, 2] }, { operation: "set", path: "/l/-", value: 9 }, '{"l":[1,2,9]}'],
  ["set beyond length", { l: [1, 2] }, { operation: "set", path: "/l/3", value: 9 }, null],
  ["set leading zero", { l: [1, 2] }, { operation: "set", path: "/l/01", value: 9 }, null],
  ["replace an index", { l: [1, 2] }, { operation: "replace", path: "/l/0", value: 9 }, '{"l":[9,2]}'],
  ["replace at length adds", { l: [1, 2] }, { operation: "replace", path: "/l/2", value: 9 }, '{"l":[1,2,9]}'],
  ["replace dash", { l: [1, 2] }, { operation: "replace", path: "/l/-", value: 9 }, null],
  ["remove an index", { l: [1, 2] }, { operation: "remove", path: "/l/0" }, '{"l":[2]}'],
  ["remove at length", { l: [1, 2] }, { operation: "remove", path: "/l/2" }, null],
  ["remove leading zero", { l: [1, 2] }, { operation: "remove", path: "/l/00" }, null],
  ["remove length", { l: [1, 2] }, { operation: "remove", path: "/l/length" }, null],
  ["append a list value", { l: [1] }, { operation: "append", path: "/l", value: [2] }, '{"l":[1,[2]]}'],
  ["set under a null parent", { p: null }, { operation: "set", path: "/p/a", value: 1 }, '{"p":{"a":1}}'],
  ["set under missing parents", {}, { operation: "set", path: "/p/q/a", value: 1 }, '{"p":{"q":{"a":1}}}'],
  ["replace under a null parent", { p: null }, { operation: "replace", path: "/p/a", value: 1 }, '{"p":{"a":1}}'],
  ["remove under a missing parent", {}, { operation: "remove", path: "/p/a" }, null],
  ["set through a scalar", { p: 3 }, { operation: "set", path: "/p/a", value: 1 }, null],
  ["append to a missing path", {}, { operation: "append", path: "/t", value: "x" }, null],
  ["append to a number", { n: 1 }, { operation: "append", path: "/n", value: "x" }, null],
];

test("path semantics match Python's apply_update, prototype-shaped keys included", () => {
  for (const [name, state, operation, expected] of BOUNDARIES) {
    // 字符串形式的初始状态经 JSON.parse 建出，__proto__ 才是自有的数据键（对象字面量里它会设原型）。
    const base = typeof state === "string" ? JSON.parse(state) : state;
    const apply = () => applyUpdate({ version: 0, state: base, unavailable: {} }, { version: 1, operations: [operation] });
    if (expected === null) assert.throws(apply, undefined, name);
    else assert.equal(JSON.stringify(apply().state), expected, name);
  }
});

test("mapping keys follow JSON, including prototype-shaped keys", () => {
  const result = applyUpdate({ version: 0, state: {} }, {
    version: 1, operations: [{ operation: "set", path: "/__proto__/label", value: "项目" }],
  });
  assert.equal(Object.hasOwn(result.state, "__proto__"), true);
  assert.equal(result.state.__proto__.label, "项目");
  assert.equal({}.label, undefined);
});

test("snapshot frames establish or replace the current baseline", () => {
  const initial = decodeEvent("snapshot", '{"version":0,"state":{"items":[]}}');
  const first = applyFrame(null, initial);
  const next = applyFrame(first, decodeEvent("update",
    '{"since":0,"version":1,"operations":[{"operation":"append","path":"/items","value":"甲"}]}'));
  assert.deepEqual(next.state.items, ["甲"]);
  const rerooted = applyFrame(next, decodeEvent("snapshot", '{"version":8,"state":{"items":["乙"]}}'));
  assert.equal(rerooted.version, 8);
  assert.deepEqual(rerooted.state.items, ["乙"]);
  assert.equal(decodeEvent("heartbeat", ""), null);
  assert.throws(() => applyFrame(null, { kind: "update", value: { version: 1, operations: [] } }), /initial snapshot/);
});

test("an update that does not follow the last frame is refused, while applyUpdate does not check versions", () => {
  // 同一条流上每份更新都接在前一帧的版本上；接不上就是中间丢了一帧，照样应用会悄悄与服务端分开。
  const base = applyFrame(null, decodeEvent("snapshot", '{"version":1,"state":{"count":1}}'));
  for (const [since, version] of [[2, 3], [0, 1], [0, 0]]) {
    assert.throws(
      () => applyFrame(base, { kind: "update", value: { since, version, operations: [{ operation: "set", path: "/count", value: 2 }] } }),
      new RegExp(`update from version ${since} to ${version} does not follow version 1`),
    );
  }
  // 衔接是流的性质，不是一组操作的性质：applyUpdate 只把操作应用到状态上。
  assert.equal(applyUpdate(base, { version: 1, operations: [{ operation: "set", path: "/count", value: 2 }] }).state.count, 2);
});

test("an update with a matching start but an older end cannot move a snapshot backwards", () => {
  const base = applyFrame(null, decodeEvent("snapshot", '{"version":7,"state":{"count":1}}'));
  assert.throws(
    () => applyFrame(base, decodeEvent("update", '{"since":7,"version":6,"operations":[]}')),
    /update from version 7 to 6 goes backwards/,
  );
});

test("an empty confirmation at the same version is accepted and keeps the state", () => {
  const base = applyFrame(null, decodeEvent("snapshot", '{"version":7,"state":{"count":1}}'));
  const confirmed = applyFrame(base, decodeEvent("update", '{"since":7,"version":7,"operations":[]}'));
  assert.equal(confirmed.version, 7);
  assert.equal(confirmed.state, base.state);
});

test("a catch-up update spans several commits from the version it follows", () => {
  const base = applyFrame(null, decodeEvent("snapshot", '{"version":1,"state":{"text":"你好","count":1},"unavailable":{}}'));
  const caught = applyFrame(base, decodeEvent("update", JSON.stringify({
    since: 1, version: 5,
    operations: [
      { operation: "append", path: "/text", value: "，" }, { operation: "append", path: "/text", value: "小亮" },
      { operation: "replace", path: "/count", value: 4 },
    ],
    unavailable: { reset: "正在写" },
  })));
  assert.deepEqual([caught.version, caught.state, caught.unavailable], [5, { text: "你好，小亮", count: 4 }, { reset: "正在写" }]);
});

test("a batch inserts into arrays and writes an own __proto__ key without changing the prototype", () => {
  const base = applyFrame(null, decodeEvent("snapshot", '{"version":0,"state":{"items":["a","b"],"mapping":{}}}'));
  const after = applyUpdate(base, { version: 3, operations: [
    { operation: "set", path: "/items/1", value: "inserted" },
    { operation: "replace", path: "/items/2", value: "replaced" },
    { operation: "set", path: "/mapping/__proto__", value: { n: 1 } },
    { operation: "replace", path: "/mapping/__proto__/n", value: 2 },
  ] });
  assert.deepEqual(after.state.items, ["a", "inserted", "replaced"]);
  assert.deepEqual(after.state.mapping, { ["__proto__"]: { n: 2 } });
  assert.ok(Object.hasOwn(after.state.mapping, "__proto__"));
  assert.equal(Object.getPrototypeOf(after.state.mapping), Object.prototype);
  assert.ok(Object.isFrozen(after.state.mapping["__proto__"]));
  assert.deepEqual(base.state, { items: ["a", "b"], mapping: {} });
});

test("an out-of-bounds array insertion is rejected after earlier operations in the batch", () => {
  const base = applyFrame(null, decodeEvent("snapshot", '{"version":0,"state":{"items":["a"]}}'));
  assert.throws(() => applyUpdate(base, { version: 2, operations: [
    { operation: "set", path: "/items/1", value: "b" },
    { operation: "set", path: "/items/3", value: "out of bounds" },
  ] }), { name: "RangeError", message: "array index 3 out of range" });
  assert.deepEqual(base.state.items, ["a"]);
});

test("object events carry the frame under its object and end one object at a time", () => {
  const life = '"life":{"runtime":"r","order":2}';
  const first = decodeObjectEvent("snapshot",
    `{"object_id":"fern",${life},"frame":{"version":0,"state":{"items":[]},"unavailable":{}}}`);
  assert.equal(first.objectId, "fern");
  assert.deepEqual(first.life, { runtime: "r", order: 2 });
  const baseline = applyFrame(null, first.frame);
  const update = decodeObjectEvent("update",
    `{"object_id":"fern",${life},"frame":{"since":0,"version":1,"operations":[{"operation":"append","path":"/items","value":"甲"}]}}`);
  assert.deepEqual(applyFrame(baseline, update.frame).state.items, ["甲"]);
  assert.deepEqual(decodeObjectEvent("closed", `{"object_id":"fern",${life}}`), { objectId: "fern", life: { runtime: "r", order: 2 }, end: "closed" });
  assert.deepEqual(decodeObjectEvent("removed", `{"object_id":"fern",${life}}`), { objectId: "fern", life: { runtime: "r", order: 2 }, end: "removed" });
  assert.equal(decodeObjectEvent("heartbeat", ""), null);
  assert.throws(() => decodeObjectEvent("snapshot", `{${life},"frame":{"version":0,"state":{},"unavailable":{}}}`), /snapshot event without an object_id/);
  assert.throws(() => decodeObjectEvent("update", `{"object_id":"fern",${life}}`), /update event without a frame/);
  assert.throws(() => decodeObjectEvent("closed", "{}"), /closed event without an object_id/);
  // 认不出属于哪一生，也就不知道这一项是旧对象的收尾还是新对象的帧。
  assert.throws(() => decodeObjectEvent("closed", '{"object_id":"fern"}'), /closed event without a life/);
  assert.throws(() => decodeObjectEvent("snapshot", '{"object_id":"fern","life":{"runtime":"r"},"frame":{"version":0,"state":{},"unavailable":{}}}'), /snapshot event without a life/);
  assert.throws(() => decodeObjectEvent("update", "{garbled"), SyntaxError);
});

test("invalid operations and mapping paths fail instead of inventing conversions", () => {
  const before = { version: 0, state: { count: 1, items: [] } };
  for (const operation of [
    { operation: "append", path: "/count", value: 2 },
    { operation: "remove", path: "/missing" },
    { operation: "set", path: "", value: 1 },
    { operation: "replace", path: "count", value: 1 },
    { operation: "unknown", path: "/count" },
  ]) {
    assert.throws(() => applyUpdate(before, { version: 1, operations: [operation] }));
  }
});

test("empty mapping keys survive every path position", () => {
  const next = applyUpdate({ version: 0, state: {} }, {
    version: 1,
    operations: [
      { operation: "set", path: "/", value: { "": "first" } },
      { operation: "append", path: "//", value: " second" },
      { operation: "set", path: "/meta//a~1b", value: 3 },
    ],
  });
  assert.deepEqual(next.state, { "": { "": "first second" }, meta: { "": { "a/b": 3 } } });
  const removed = applyUpdate(next, {
    version: 2, operations: [{ operation: "remove", path: "/meta//a~1b" }],
  });
  assert.deepEqual(removed.state.meta, { "": {} });
});

test("standard array positions are applied by JSON Patch", () => {
  const next = applyUpdate({version: 0, state: {items: []}}, {
    version: 1, operations: [{operation: "set", path: "/items/0", value: "one"}],
  });
  assert.deepEqual(next.state.items, ["one"]);
});

test("array replacement preserves length", () => {
  const next = applyUpdate({version: 0, state: {items: [1, 2]}}, {
    version: 1, operations: [{operation: "replace", path: "/items/0", value: 3}],
  });
  assert.deepEqual(next.state.items, [3, 2]);
});

test("the unavailable table belongs to the version it travels with", () => {
  const first = applyFrame(null, decodeEvent("snapshot",
    '{"version":0,"state":{"status":"working"},"unavailable":{"resume":"园丁没有在休息"}}'));
  const unchanged = applyFrame(first, decodeEvent("update",
    '{"since":0,"version":1,"operations":[{"operation":"replace","path":"/status","value":"working"}]}'));
  assert.deepEqual(unchanged.unavailable, { resume: "园丁没有在休息" });
  const paused = applyFrame(unchanged, decodeEvent("update",
    '{"since":1,"version":2,"operations":[{"operation":"replace","path":"/status","value":"paused"}],"unavailable":{"pause":"园丁已经在休息"}}'));
  assert.deepEqual(paused.unavailable, { pause: "园丁已经在休息" });
  const tableOnly = applyFrame(paused, decodeEvent("update", '{"since":2,"version":3,"operations":[],"unavailable":{}}'));
  assert.deepEqual(tableOnly.unavailable, {});
  assert.equal(tableOnly.state.status, "paused");
  assert.equal(tableOnly.state, paused.state, "只换表的更新不复制状态");
  assert.throws(() => { paused.unavailable.pause = "外部修改"; }, TypeError);
  assert.deepEqual(first.unavailable, { resume: "园丁没有在休息" });
});

test("cold belongs to the version it travels with", () => {
  const missing = applyFrame(null, decodeEvent("snapshot", '{"version":0,"state":{"returned":false}}'));
  assert.equal(missing.cold, false, "没有 cold 的基线当作不冷");
  const first = applyFrame(null, decodeEvent("snapshot", '{"version":0,"state":{"returned":false},"unavailable":{},"cold":false}'));
  const returned = applyFrame(first, decodeEvent("update",
    '{"since":0,"version":1,"operations":[{"operation":"replace","path":"/returned","value":true}],"cold":true}'));
  assert.equal(returned.cold, true);
  const unchanged = applyFrame(returned, decodeEvent("update", '{"since":1,"version":2,"operations":[{"operation":"replace","path":"/returned","value":true}]}'));
  assert.equal(unchanged.cold, true, "没有 cold 的更新沿用上一版");
  const warmed = applyFrame(unchanged, decodeEvent("update", '{"since":2,"version":3,"operations":[],"cold":false}'));
  assert.equal(warmed.cold, false);
  assert.equal(warmed.state, unchanged.state, "只换 cold 的更新不复制状态");
});

// 追赶更新把几千次提交的操作装在一帧里，一帧的应用要与逐帧应用同一个结论（Hypermorph 的“追赶更新是一帧”）。
function random(seed) {
  let value = seed;
  return () => {
    value = (value * 1103515245 + 12345) % 2147483648;
    return value / 2147483648;
  };
}
const KEYS = ["a", "b", "", "__proto__", "constructor", "0", "1", "-"];
function pick(next, items) {
  return items[Math.floor(next() * items.length)];
}
function value(next, depth = 0) {
  const roll = next();
  if (depth < 2 && roll < 0.2) return Array.from({ length: Math.floor(next() * 3) }, () => value(next, depth + 1));
  if (depth < 2 && roll < 0.4) return Object.fromEntries(Array.from({ length: Math.floor(next() * 3) }, () => [pick(next, KEYS), value(next, depth + 1)]));
  return pick(next, ["x", "yz", "", 1, 0, null, true]);
}
function paths(node, prefix = []) {
  const found = prefix.length ? [prefix] : [];
  if (node !== null && typeof node === "object") {
    for (const key of Object.keys(node)) found.push(...paths(node[key], [...prefix, key]));
  }
  return found;
}
function pointer(parts) {
  return "/" + parts.map((part) => part.replaceAll("~", "~0").replaceAll("/", "~1")).join("/");
}
function candidate(next, state) {
  // kept 留给“没碰过的子树与上一帧共享”那一条断言，操作不走进它。
  const known = paths({ f: state.f, g: state.g });
  let parts = known.length ? pick(next, known) : [pick(next, ["f", "g"])];
  if (next() < 0.3) parts = [...parts, pick(next, KEYS)];
  const kind = pick(next, ["set", "replace", "remove", "append", "append", "append"]);
  const operation = { operation: kind, path: pointer(parts) };
  if (kind !== "remove") operation.value = kind === "append" && next() < 0.7 ? pick(next, ["x", "yz", "，"]) : value(next);
  return operation;
}
// 边生成边在一份工作副本上试：大多数操作接得上，一帧才长得起来；接不上的偶尔留一条收尾，对照两边报的错。
function operations(next, before, count) {
  const result = [];
  let working = before;
  for (let tries = 0; result.length < count && tries < count * 20; tries += 1) {
    const operation = candidate(next, working.state);
    try {
      working = applyUpdate(working, { version: 0, operations: [operation] });
    } catch {
      if (next() < 0.05) return [...result, operation];
      continue;
    }
    result.push(operation);
    // 同一路径上接连的追加是追赶更新最常见的形状。
    if (operation.operation === "append" && typeof operation.value === "string" && next() < 0.6) {
      result.push({ ...operation, value: "后" }, { ...operation, value: "续" });
      working = applyUpdate(working, { version: 0, operations: result.slice(-2) });
    }
  }
  return result;
}
function outcome(apply) {
  try {
    return { state: JSON.stringify(apply().state) };
  } catch (error) {
    return { error: `${error.constructor.name}: ${error.message}` };
  }
}
function deeplyFrozen(node) {
  if (node === null || typeof node !== "object") return true;
  return Object.isFrozen(node) && Object.values(node).every(deeplyFrozen);
}

test("one frame of many operations agrees with applying them one frame each", () => {
  const next = random(20261128);
  for (let round = 0; round < 400; round += 1) {
    const state = { f: value(next), g: value(next), kept: { rows: [1, 2] } };
    const before = applyFrame(null, { kind: "snapshot", value: { version: 0, state, unavailable: {} } });
    const ops = operations(next, before, 1 + Math.floor(next() * 12));
    const oneByOne = outcome(() => ops.reduce((current, operation, at) => applyUpdate(current, { version: at + 1, operations: [operation] }), before));
    let frame;
    const together = outcome(() => (frame = applyUpdate(before, { version: ops.length, operations: ops })));
    assert.deepEqual(together, oneByOne, JSON.stringify({ state, ops }));
    assert.equal(JSON.stringify(before.state), JSON.stringify(state), "成功与失败都不改输入");
    if (frame !== undefined) {
      assert.ok(deeplyFrozen(frame.state), "结果整棵深冻结");
      assert.equal(frame.state.kept, before.state.kept, "没碰过的子树与上一帧共享");
    }
  }
});

test("one frame copies each container once, however many operations reach it", () => {
  const entries = Object.fromEntries(Array.from({ length: 1000 }, (_, at) => [String(at), { text: "" }]));
  const before = applyFrame(null, { kind: "snapshot", value: { version: 0, state: { flights: entries }, unavailable: {} } });
  const ops = Array.from({ length: 2000 }, (_, at) => ({ operation: "append", path: `/flights/${at % 20}/text`, value: "字" }));
  // 数这一帧冻结了几个容器：逐条复制时每条操作沿路径复制并冻结三层，每个容器复制一次时只有根、flights 与二十件。
  const freeze = Object.freeze;
  let frozenContainers = 0;
  Object.freeze = (node) => {
    if (node !== null && typeof node === "object" && !("version" in node)) frozenContainers += 1;
    return freeze(node);
  };
  let after;
  try {
    after = applyUpdate(before, { version: 2000, operations: ops });
  } finally {
    Object.freeze = freeze;
  }
  assert.equal(frozenContainers, 22);
  assert.equal(after.state.flights["0"].text, "字".repeat(100));
  assert.equal(after.state.flights["20"], before.state.flights["20"]);
});
