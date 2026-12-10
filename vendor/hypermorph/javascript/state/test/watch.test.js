import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { openObjectWatch } from "../index.js";

// 替身按顺序记录声明并由测试决定何时返回；真实服务器上的往返见
// tests/clients/test_object_watch_state.py。
class FakeSource {
  static CLOSED = 2;
  static last = null;
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.listeners = new Map();
    this.onerror = null;
    FakeSource.last = this;
  }
  addEventListener(name, listener) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), listener]);
  }
  emit(name, data) {
    this.raw(name, JSON.stringify(data));
  }
  raw(name, text) {
    for (const listener of this.listeners.get(name) ?? []) listener({ type: name, data: text });
  }
  drop() {
    this.readyState = 0;
    this.onerror();
  }
  // 浏览器放弃这条连接：响应不是 200 的事件流（例如代理在服务不在时回的 502）。
  refuse() {
    this.readyState = FakeSource.CLOSED;
    this.onerror();
  }
  close() {
    this.readyState = FakeSource.CLOSED;
  }
}

function server() {
  const declarations = [];
  const pending = [];
  let nextPut = Promise.withResolvers();
  let reply = () => ({ ok: true, status: 200, json: async () => ({ absent: [] }) });
  return {
    declarations,
    pending,
    nextPut: () => nextPut.promise,
    answer(next) {
      reply = next;
    },
    fetch(url, init) {
      declarations.push({ url, ...JSON.parse(init.body) });
      nextPut.resolve();
      nextPut = Promise.withResolvers();
      return new Promise((resolve, reject) =>
        pending.push(() => {
          try {
            resolve(reply());
          } catch (error) {
            reject(error);
          }
        }),
      );
    },
    async settle() {
      for (let round = 0; round < 5; round++) {
        while (pending.length) pending.shift()();
        // setImmediate 而不是 setTimeout：退避的测试替换了 setTimeout，让出一轮仍要真的发生。
        await new Promise((done) => setImmediate(done));
      }
    },
  };
}

// 服务端写下的错误信封：真实的 JSON 响应，与 http/application.py 的 JSONResponse 相同。
function refused(status, error) {
  return new Response(JSON.stringify({ detail: error.message, error }), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const accepted = () => ({ ok: true, status: 200, json: async () => ({ absent: [] }) });

// 每一项都带着它的一生；没有特别说明时，各对象都在它的第一生里。
const LIFE = Object.freeze({ runtime: "r", order: 1 });

function snapshot(objectId, version, value, life = LIFE) {
  return { object_id: objectId, life, frame: { version, state: { value }, unavailable: {}, cold: false } };
}

// 条目的快照与状态；最近一帧与失败另有测试。
function seen(watch, objectId) {
  const { snapshot, status } = watch.read(objectId);
  return { snapshot, status };
}

function opened(fake, identity = "w1") {
  const watch = openObjectWatch({ baseUrl: "http://desk", EventSource: FakeSource, fetch: fake.fetch });
  const source = FakeSource.last;
  if (identity !== null) source.emit("opened", { watch: identity });
  return { watch, source };
}

test("holds made in one tick become one declaration once the watch has an identity", async () => {
  const fake = server();
  const watch = openObjectWatch({ baseUrl: "http://desk", EventSource: FakeSource, fetch: fake.fetch });
  const source = FakeSource.last;
  assert.equal(source.url, "http://desk/objects/watch");
  watch.hold("a");
  watch.hold("b", { paused: true });
  await fake.settle();
  assert.deepEqual(fake.declarations, []);
  source.emit("opened", { watch: "w/1" });
  await fake.settle();
  assert.deepEqual(fake.declarations, [
    { url: "http://desk/objects/watch/w%2F1", objects: ["a", "b"], paused: ["b"] },
  ]);
  assert.deepEqual(seen(watch, "a"), { snapshot: null, status: "connecting" });
  assert.equal(watch.read("b").status, "paused");
  source.emit("snapshot", snapshot("a", 0, 1));
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 0, state: { value: 1 }, unavailable: {}, cold: false }, status: "live" });
  assert.equal(watch.read("c").status, "unwatched");
});

test("holders of one object share it: it pauses when all pause and leaves with the last", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const first = watch.hold("a");
  const second = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  let wakes = 0;
  watch.subscribe(() => wakes++);
  first.pause();
  await fake.settle();
  assert.equal(watch.read("a").status, "live");
  second.pause();
  await fake.settle();
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 0, state: { value: 1 }, unavailable: {}, cold: false }, status: "paused" });
  first.release();
  first.release();
  first.resume();
  second.release();
  await fake.settle();
  assert.deepEqual(
    fake.declarations.map(({ objects, paused }) => ({ objects, paused })),
    [{ objects: ["a"], paused: [] }, { objects: ["a"], paused: ["a"] }, { objects: [], paused: [] }],
  );
  assert.equal(watch.read("a").status, "unwatched");
  assert.ok(wakes > 0);
  source.emit("update", { object_id: "a", life: LIFE, frame: { since: 0, version: 1, operations: [] } });
  assert.equal(watch.read("a").status, "unwatched");
});

test("a declaration in flight holds later changes until it returns", async () => {
  const fake = server();
  const { watch } = opened(fake);
  watch.hold("a");
  await new Promise((done) => setTimeout(done, 0));
  watch.hold("b");
  watch.hold("c");
  await new Promise((done) => setTimeout(done, 0));
  assert.equal(fake.declarations.length, 1);
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"], ["a", "b", "c"]]);
});

test("after a dropped connection the next opened gets the whole declaration again", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  source.drop();
  assert.equal(watch.read("a").status, "connecting");
  watch.hold("b");
  await fake.settle();
  assert.equal(fake.declarations.length, 1);
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  // a 带着断线前的快照接上：声明里写出它手里的一生与版本；b 还没有快照，不带。
  assert.deepEqual(fake.declarations.at(-1), {
    url: "http://desk/objects/watch/w2",
    objects: ["a", "b"],
    paused: [],
    since: { a: { runtime: "r", order: 1, version: 0 } },
  });
  source.emit("snapshot", snapshot("a", 3, 4));
  assert.deepEqual(seen(watch, "a").snapshot.state, { value: 4 });
});

test("after a reconnect a healthy entry declares what it holds once, and a catch-up update joins it to now", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 2, 1));
  source.drop();
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1).since, { a: { runtime: "r", order: 1, version: 2 } });
  // 服务端从第 2 版接到此刻：一份追赶更新，跨过三次提交。
  source.emit("update", { object_id: "a", life: LIFE, frame: { since: 2, version: 5, operations: [{ operation: "set", path: "/value", value: 7 }] } });
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 5, state: { value: 7 }, unavailable: {}, cold: false }, status: "live" });
  // 帧到了不重发声明；之后的声明不再带 since：它已经在服务端的组里。
  const sent = fake.declarations.length;
  source.emit("update", update("a", 6, [{ operation: "set", path: "/value", value: 8 }]));
  await fake.settle();
  assert.equal(fake.declarations.length, sent);
  watch.hold("b");
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w2", objects: ["a", "b"], paused: [] });
});

test("reconnect declares cursors for every identity, including __proto__", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  watch.hold("__proto__");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 1, 1));
  source.emit("snapshot", snapshot("__proto__", 3, 2));
  source.drop();
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1).since, {
    a: { ...LIFE, version: 1 },
    ["__proto__"]: { ...LIFE, version: 3 },
  });
  watch.close();
});

for (const keepAnother of [false, true]) {
  test(`a lost reconnect reply cannot reuse a cursor after sending removal (another holder: ${keepAnother})`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const fake = server();
    const { watch, source } = opened(fake);
    t.after(() => watch.close());
    const first = watch.hold("a");
    const remaining = keepAnother ? ["b"] : [];
    if (keepAnother) watch.hold("b");
    await fake.settle();
    source.emit("snapshot", snapshot("a", 1, 1));
    source.drop();
    source.emit("opened", { watch: "w2" });
    let group;
    fake.answer(() => {
      group = fake.declarations.at(-1).objects;
      if (keepAnother) {
        return { ok: true, status: 200, json: async () => { throw new TypeError("the reply body was lost"); } };
      }
      throw new TypeError("the reply was lost");
    });
    await fake.settle();
    assert.deepEqual(group, ["a", ...remaining]);
    assert.deepEqual(fake.declarations.at(-1).since, { a: { ...LIFE, version: 1 } });

    first.release();
    t.mock.timers.runAll();
    await new Promise((done) => setImmediate(done));
    assert.deepEqual(fake.declarations.at(-1).objects, remaining);
    assert.equal(fake.pending.length, 1, "the removal PUT is still in flight");
    watch.hold("a");
    fake.answer(() => {
      group = fake.declarations.at(-1).objects;
      return accepted();
    });
    await fake.settle();
    assert.ok(group.includes("a"));

    // removed 与重新加入的首帧可以一起到达；旧游标会让后者变成接不上的更新。
    source.emit("removed", { object_id: "a", life: LIFE });
    const { since } = fake.declarations.at(-1);
    if (Object.hasOwn(since ?? {}, "a")) {
      source.emit("update", { object_id: "a", life: LIFE, frame: { since: 1, version: 1, operations: [] } });
    } else {
      source.emit("snapshot", snapshot("a", 2, 2));
    }
    assert.deepEqual(seen(watch, "a"), { snapshot: { version: 2, state: { value: 2 }, unavailable: {}, cold: false }, status: "live" });
    assert.equal(since, undefined);
  });
}

test("an empty catch-up update tells an entry that what it holds is now", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 4, 1));
  source.drop();
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.equal(watch.read("a").status, "connecting");
  source.emit("update", { object_id: "a", life: LIFE, frame: { since: 4, version: 4, operations: [] } });
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 4, state: { value: 1 }, unavailable: {}, cold: false }, status: "live" });
});

test("failed and absent entries do not declare what they hold: they want a new baseline", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  fake.answer(absentAnswer("mint"));
  watch.hold("a");
  watch.hold("mint");
  await fake.settle();
  fake.answer(accepted);
  source.emit("snapshot", snapshot("a", 0, 1));
  // 丢了一帧：a 失败，快照停在第 0 版。
  source.emit("update", update("a", 2, [{ operation: "set", path: "/value", value: 3 }]));
  assert.equal(watch.read("a").status, "failed");
  assert.equal(watch.read("mint").status, "absent");
  source.drop();
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w2", objects: ["a", "mint"], paused: [] });
});

test("an entry removed and held again on the same connection does not declare what it held", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const first = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 1, 1));
  first.release();
  await fake.settle();
  watch.hold("a");
  await fake.settle();
  // 移除已经发出、removed 可能还在路上：再持有等新的基线，不从手里的版本接。
  assert.deepEqual(
    fake.declarations.map(({ objects, since }) => ({ objects, since })),
    [
      { objects: ["a"], since: undefined },
      { objects: [], since: undefined },
      { objects: ["a"], since: undefined },
    ],
  );
});

test("a declaration refused with an envelope still carries what the entries hold the next time", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 1, 1));
  source.drop();
  fake.answer(() => refused(400, { identifier: "hypermorph.http.application.WatchDeclarationError", message: "no" }));
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  const declared = fake.declarations.length;
  // 被拒的声明照不含 since 的文本记作已发出：同一份不再重发。
  await fake.settle();
  assert.equal(fake.declarations.length, declared);
  fake.answer(accepted);
  watch.hold("b");
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1).since, { a: { runtime: "r", order: 1, version: 1 } });
});

test("a removed object that is held again waits for its new baseline", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  source.emit("removed", { object_id: "a", life: LIFE });
  assert.deepEqual(seen(watch, "a"), { snapshot: null, status: "connecting" });
});

test("released and held again in one tick, an object keeps its state: the server never saw it leave", async () => {
  // 一个页面换到另一个页面：同一次提交里旧屏幕释放、新屏幕持有同一个对象。
  const fake = server();
  const { watch, source } = opened(fake);
  const before = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  before.release();
  assert.equal(watch.read("a").status, "unwatched");
  watch.hold("a");
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"]]);
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 0, state: { value: 1 }, unavailable: {}, cold: false }, status: "live" });
});

test("held again while its removal is in flight, an object waits for the removal and the next baseline", { timeout: 5000 }, async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const before = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  before.release();
  await fake.nextPut();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"], []]);
  // 移除还在路上，仍在组里的对象照常收帧。
  source.emit("update", { object_id: "a", life: LIFE, frame: { since: 0, version: 1, operations: [] } });
  watch.hold("a");
  assert.equal(watch.read("a").status, "live");
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"], [], ["a"]]);
  source.emit("removed", { object_id: "a", life: LIFE });
  assert.deepEqual(seen(watch, "a"), { snapshot: null, status: "connecting" });
  source.emit("snapshot", snapshot("a", 2, 3));
  assert.deepEqual(seen(watch, "a").snapshot.state, { value: 3 });
  assert.equal(watch.read("a").status, "live");
});

test("a successful PUT sent before closed cannot confirm the declaration for a new life", { timeout: 5000 }, async (t) => {
  const fake = server();
  const { watch, source } = opened(fake);
  t.after(() => watch.close());
  const before = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 1, 1));
  assert.equal(watch.read("a").status, "live");

  const receipt = Promise.withResolvers();
  fake.answer(() => receipt.promise);
  watch.holdDirectory();
  await fake.nextPut();
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w1", objects: ["a"], paused: [], directory: true });
  fake.pending.shift()();

  source.emit("closed", { object_id: "a", life: LIFE });
  assert.equal(watch.read("a").status, "closed");
  before.release();
  watch.hold("a");
  assert.equal(watch.read("a").status, "connecting");
  assert.equal(fake.declarations.length, 2);

  fake.answer(accepted);
  receipt.resolve(accepted());
  await fake.settle();
  assert.equal(fake.declarations.length, 3);
  assert.deepEqual(fake.declarations[2], fake.declarations[1], "identical text must be sent again for the new life");
  const life = { ...LIFE, order: LIFE.order + 1 };
  source.emit("snapshot", snapshot("a", 0, 2, life));
  assert.equal(watch.read("a").status, "live");
  assert.deepEqual(watch.read("a").life, life);
});

test("a refused declaration does not take a released object out of the group", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const before = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  const refusal = { identifier: "hypermorph.http.application.WatchDeclarationError", message: "no" };
  fake.answer(() => refused(400, refusal));
  before.release();
  await fake.settle();
  fake.answer(() => ({ ok: true, status: 200, json: async () => ({ absent: [] }) }));
  watch.hold("a");
  await fake.settle();
  // 服务端的组里一直有它：不会再来基线，进度必须还在。
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 0, state: { value: 1 }, unavailable: {}, cold: false }, status: "live" });
});

test("a closed object leaves the declaration and ended closes everything for good", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  watch.hold("b");
  await fake.settle();
  source.emit("closed", { object_id: "a", life: LIFE });
  await fake.settle();
  assert.equal(watch.read("a").status, "closed");
  assert.deepEqual(fake.declarations.at(-1).objects, ["b"]);
  source.emit("ended", {});
  assert.equal(source.readyState, FakeSource.CLOSED);
  source.onerror();
  assert.equal(watch.read("b").status, "closed");
  watch.hold("c");
  await fake.settle();
  assert.equal(watch.read("c").status, "closed");
  assert.equal(fake.declarations.length, 2);
});

test("a closed object let go by its last holder starts over when held again: the identity may be open again", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const before = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  source.emit("closed", { object_id: "a", life: LIFE });
  await fake.settle();
  // 还持有着：停在结束上，不再声明它。
  assert.equal(watch.read("a").status, "closed");
  before.release();
  watch.hold("a");
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"], [], ["a"]]);
  assert.deepEqual(seen(watch, "a"), { snapshot: null, status: "connecting" });
  source.emit("snapshot", snapshot("a", 0, 7));
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 0, state: { value: 7 }, unavailable: {}, cold: false }, status: "live" });
});

test("a refused declaration is reported once; a lost watch waits for the next opened", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  // Runtime 正在关闭时加入对象被拒：服务端写下的错误信封。没有打开的身份不是拒绝，见下面 absent 的几条。
  const refusal = { identifier: "hypermorph.runtime.lifecycle.RuntimeClosedError", message: "runtime is closing" };
  fake.answer(() => refused(503, refusal));
  watch.hold("cactus");
  await fake.settle();
  assert.deepEqual(watch.failure, { status: 503, error: refusal });
  assert.equal(fake.declarations.length, 1);
  fake.answer(() => ({ ok: true, status: 200, json: async () => ({ absent: [] }) }));
  watch.hold("a");
  await fake.settle();
  assert.equal(watch.failure, null);
  const lost = { identifier: "hypermorph.http.application.WatchNotFoundError", message: "w1" };
  fake.answer(() => refused(404, lost));
  const seen = [];
  watch.subscribe(() => seen.push(watch.connection));
  watch.hold("b");
  await fake.settle();
  // 身份丢失也要通知：状态栏据此从“已连接”回到“连接中”。
  assert.equal(watch.connection, "connecting");
  assert.equal(seen.at(-1), "connecting");
  watch.hold("c");
  await fake.settle();
  assert.equal(fake.declarations.length, 3);
  assert.equal(watch.failure, null);
  fake.answer(() => {
    throw new TypeError("network down");
  });
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.deepEqual(watch.failure, { status: 0, error: "TypeError: network down" });
  watch.close();
  assert.equal(source.readyState, FakeSource.CLOSED);
});

test("the page reads the declaration it makes and the state of its one stream", async () => {
  const fake = server();
  const watch = openObjectWatch({ baseUrl: "http://desk", EventSource: FakeSource, fetch: fake.fetch });
  const source = FakeSource.last;
  const seen = [];
  watch.subscribe(() => seen.push(watch.connection));
  assert.equal(watch.connection, "connecting");
  assert.deepEqual(watch.declaration, { objects: [], paused: [], directory: false });
  const a = watch.hold("a");
  watch.hold("b", { paused: true });
  const first = watch.declaration;
  // 声明在页面一侧立即成立，不等 opened 与服务端的回答。
  assert.deepEqual(first, { objects: ["a", "b"], paused: ["b"], directory: false });
  assert.equal(watch.declaration, first);
  assert.ok(Object.isFrozen(first) && Object.isFrozen(first.objects) && Object.isFrozen(first.paused));
  source.emit("opened", { watch: "w1" });
  assert.equal(watch.connection, "open");
  assert.equal(seen.at(-1), "open");
  a.pause();
  assert.deepEqual(watch.declaration, { objects: ["a", "b"], paused: ["a", "b"], directory: false });
  source.emit("closed", { object_id: "b", life: LIFE });
  assert.deepEqual(watch.declaration, { objects: ["a"], paused: ["a"], directory: false });
  source.drop();
  assert.equal(watch.connection, "connecting");
  source.emit("opened", { watch: "w2" });
  source.emit("ended", {});
  assert.equal(watch.connection, "ended");
  assert.deepEqual(watch.declaration, { objects: [], paused: [], directory: false });
  await fake.settle();
});

// Hypermorph#012：声明没有到达服务端时按退避重试，而不是每个微任务重发一次。

test("a declaration that does not reach the server is retried with backoff, and the latest declaration goes out", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch } = opened(fake);
  fake.answer(() => {
    throw new TypeError("network down");
  });
  watch.hold("a");
  await fake.settle();
  assert.equal(fake.declarations.length, 1);
  assert.deepEqual(watch.failure, { status: 0, error: "TypeError: network down" });
  // 间隔与 Python 的 hypermorph.clients.views.DEFAULT_RETRY 相同：50 毫秒起，翻倍，2 秒为止。
  const waits = [];
  let waited = 0;
  while (fake.declarations.length < 8) {
    const before = fake.declarations.length;
    t.mock.timers.tick(10);
    waited += 10;
    await fake.settle();
    if (fake.declarations.length > before) {
      waits.push(waited);
      waited = 0;
    }
  }
  assert.deepEqual(waits, [50, 100, 200, 400, 800, 1600, 2000]);
  // 等待中的变化不单独发出；到点发出的是最新的完整声明。
  watch.hold("b");
  await fake.settle();
  assert.equal(fake.declarations.length, 8);
  fake.answer(accepted);
  t.mock.timers.tick(2000);
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1).objects, ["a", "b"]);
  assert.equal(watch.failure, null);
  // 接受以后退避复位：下一次故障又从 50 毫秒开始。
  fake.answer(() => {
    throw new TypeError("down again");
  });
  watch.hold("c");
  await fake.settle();
  const count = fake.declarations.length;
  t.mock.timers.tick(49);
  await fake.settle();
  assert.equal(fake.declarations.length, count);
  t.mock.timers.tick(1);
  await fake.settle();
  assert.equal(fake.declarations.length, count + 1);
  watch.close();
});

test("an error page without an envelope is a passing fault, not the server's answer", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch } = opened(fake);
  fake.answer(() => new Response("<html>bad gateway</html>", { status: 502, headers: { "content-type": "text/html" } }));
  watch.hold("a");
  await fake.settle();
  assert.deepEqual(watch.failure, { status: 502, error: "HTTP 502 without an error envelope" });
  fake.answer(accepted);
  t.mock.timers.tick(50);
  await fake.settle();
  assert.equal(fake.declarations.length, 2);
  assert.equal(watch.failure, null);
  watch.close();
});

for (const [label, payload] of [["missing absent", {}], ["numeric absent", { absent: 3 }], ["non-string entry", { absent: ["a", 3] }]]) {
  test(`a successful PUT with ${label} leaves the outcome unknown and is retried`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const fake = server();
    const { watch } = opened(fake);
    t.after(() => watch.close());
    fake.answer(() => Response.json(payload));
    watch.hold("a");
    await fake.settle();
    assert.equal(fake.declarations.length, 1);
    assert.equal(watch.failure?.status, 0);
    assert.match(watch.failure.error, /absent.*array of strings/);
    assert.equal(watch.read("a").status, "connecting");
    fake.answer(accepted);
    t.mock.timers.tick(50);
    await fake.settle();
    assert.equal(fake.declarations.length, 2);
    assert.deepEqual(fake.declarations[1], fake.declarations[0]);
    assert.equal(watch.failure, null);
  });
}

test("a declaration the server refuses with an envelope is sent once and never retried", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch } = opened(fake);
  const refusal = { identifier: "hypermorph.http.application.WatchDeclarationError", message: "no" };
  fake.answer(() => refused(422, refusal));
  watch.hold("a");
  await fake.settle();
  t.mock.timers.tick(5000);
  await fake.settle();
  assert.equal(fake.declarations.length, 1);
  assert.deepEqual(watch.failure, { status: 422, error: refusal });
  watch.close();
});

test("a fetch that rejects within a microtask does not starve the event loop", () => {
  // 旧的写法在失败后立刻再 flush：fetch 不让出宏任务时，重发占满微任务队列，事件循环再也轮不到
  // 定时器。node:test 自己的 timeout 也靠定时器，同样触发不了，回归时会挂住整个测试进程。所以
  // 场景放进子进程：父进程的 spawnSync 带超时，回归时这一条以“子进程超时、没有打出定时器那一行”失败。
  const script = `
    import { openObjectWatch } from ${JSON.stringify(new URL("../watch.js", import.meta.url).href)};
    class FakeSource {
      constructor() { this.l = {}; setTimeout(() => this.emit("opened", { data: JSON.stringify({ watch: "w1" }) }), 0); }
      addEventListener(n, f) { (this.l[n] ??= []).push(f); }
      emit(n, e) { for (const f of this.l[n] ?? []) f(e); }
      close() {}
    }
    let puts = 0;
    const watch = openObjectWatch({ EventSource: FakeSource, fetch: async () => { puts++; throw new TypeError("network"); } });
    watch.hold("a");
    setTimeout(() => { console.log("timer fired; PUT so far: " + puts); watch.close(); }, 200);
  `;
  const run = spawnSync(process.execPath, ["--input-type=module", "-e", script], { encoding: "utf8", timeout: 5000 });
  assert.equal(run.signal, null, `重发占满了微任务队列：子进程 5 秒内没有轮到定时器，被 ${run.signal} 结束`);
  assert.equal(run.status, 0, run.stderr);
  // 200 毫秒里按退避只发出几次（0、50、150 毫秒），而不是成百上千次。
  assert.match(run.stdout, /^timer fired; PUT so far: [1-4]\n$/);
});

test("a new opened and close() call off a waiting retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch, source } = opened(fake);
  fake.answer(() => {
    throw new TypeError("network down");
  });
  watch.hold("a");
  await fake.settle();
  // 重试属于旧身份：新的 opened 立刻向新身份声明，不等旧的定时器。
  fake.answer(accepted);
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ url }) => url), ["http://desk/objects/watch/w1", "http://desk/objects/watch/w2"]);
  assert.equal(watch.failure, null);
  fake.answer(() => {
    throw new TypeError("network down");
  });
  watch.hold("b");
  await fake.settle();
  assert.equal(fake.declarations.length, 3);
  watch.close();
  t.mock.timers.tick(5000);
  await fake.settle();
  assert.equal(fake.declarations.length, 3);
});

// 页面的协议区读最近一帧；坏帧只让那个对象失败，等新的基线。

function update(objectId, version, operations, life = LIFE) {
  return { object_id: objectId, life, frame: { since: version - 1, version, operations } };
}

test("an entry carries the last applied frame; a new baseline replaces it and a lost connection clears it", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  assert.equal(watch.read("a").frame, null);
  source.emit("snapshot", snapshot("a", 0, 1));
  assert.deepEqual(watch.read("a").frame, { kind: "snapshot", value: { version: 0, state: { value: 1 }, unavailable: {}, cold: false } });
  source.emit("update", update("a", 1, [{ operation: "set", path: "/value", value: 2 }]));
  const entry = watch.read("a");
  assert.equal(entry.frame.kind, "update");
  assert.equal(entry.frame.value.version, 1);
  assert.deepEqual(entry.snapshot.state, { value: 2 });
  // 断线清空帧，保留快照供页面展示和下一条连接续接。
  source.drop();
  assert.equal(watch.read("a").frame, null);
  assert.deepEqual(watch.read("a").snapshot.state, { value: 2 });
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  source.emit("snapshot", snapshot("a", 5, 9));
  assert.deepEqual(watch.read("a").frame, { kind: "snapshot", value: { version: 5, state: { value: 9 }, unavailable: {}, cold: false } });
  source.emit("removed", { object_id: "a", life: LIFE });
  assert.equal(watch.read("a").frame, null);
});

test("a frame that cannot be applied fails that object only, without an uncaught error, until a new baseline", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  watch.hold("b");
  await fake.settle();
  let wakes = 0;
  watch.subscribe(() => wakes++);
  // 没有基线就来了更新：应用不上。
  assert.doesNotThrow(() => source.emit("update", update("a", 1, [])));
  assert.equal(watch.read("a").status, "failed");
  assert.match(watch.read("a").failure, /initial snapshot/);
  assert.ok(wakes > 0, "失败要交给订阅者");
  source.emit("snapshot", snapshot("b", 0, 1));
  assert.equal(watch.read("b").status, "live");
  assert.equal(watch.read("b").failure, null);
  source.emit("snapshot", snapshot("a", 2, 3));
  assert.equal(watch.read("a").status, "live");
  assert.equal(watch.read("a").failure, null);
  // 有了基线以后的坏帧：快照停在最后应用的那一版，之后的更新接不上版本，不再应用，直到新的基线。
  assert.doesNotThrow(() => source.emit("update", update("a", 3, [{ operation: "remove", path: "/missing" }])));
  const failed = watch.read("a");
  assert.equal(failed.status, "failed");
  assert.match(failed.failure, /missing state path/);
  assert.deepEqual(failed.snapshot.state, { value: 3 });
  assert.equal(failed.frame.kind, "snapshot", "最近一帧是最后应用成功的那一帧");
  source.emit("update", update("a", 4, [{ operation: "set", path: "/value", value: 4 }]));
  assert.equal(watch.read("a"), failed, "失败以后的更新不改变条目");
  source.emit("snapshot", snapshot("a", 7, 8));
  assert.deepEqual(watch.read("a").snapshot.state, { value: 8 });
  assert.equal(watch.read("a").status, "live");
  assert.equal(watch.read("a").failure, null);
});

test("a lost update fails that object until a new baseline, instead of applying the next one", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  watch.hold("b");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 0));
  source.emit("snapshot", snapshot("b", 0, 0));
  source.emit("update", update("a", 1, [{ operation: "set", path: "/value", value: 1 }]));
  // 版本 2 在传输上丢了：版本 3 的更新操作上应用得上，接不上的是版本。
  assert.doesNotThrow(() => source.emit("update", update("a", 3, [{ operation: "set", path: "/value", value: 3 }])));
  const failed = watch.read("a");
  assert.equal(failed.status, "failed");
  assert.match(failed.failure, /update from version 2 to 3 does not follow version 1/);
  assert.deepEqual(failed.snapshot.state, { value: 1 }, "快照停在最后应用成功的那一版");
  assert.equal(watch.read("b").status, "live", "别的对象照常");
  source.emit("snapshot", snapshot("a", 5, 5));
  assert.equal(watch.read("a").status, "live");
  assert.deepEqual(watch.read("a").snapshot.state, { value: 5 });
});

test("an unreadable payload fails every object still open on the stream, without throwing, until each gets its own baseline", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  for (const id of ["a", "b", "c"]) watch.hold(id);
  await fake.settle();
  source.emit("snapshot", { object_id: "a", life: LIFE, frame: { version: 1, state: { value: 1, list: [] }, unavailable: {}, cold: false } });
  source.emit("snapshot", snapshot("b", 1, 1));
  source.emit("snapshot", snapshot("c", 0, 5));
  source.emit("closed", { object_id: "c", life: LIFE });
  let wakes = 0;
  watch.subscribe(() => wakes++);
  const closed = watch.read("c");
  // 读不出是谁的帧：丢掉的可能是 a 的一次 append，a 的下一份更新照样应用得上，状态会悄悄分开。
  assert.doesNotThrow(() => source.raw("update", "{garbled"));
  for (const id of ["a", "b"]) {
    assert.equal(watch.read(id).status, "failed");
    assert.match(watch.read(id).failure, /^unreadable update event: /);
  }
  assert.equal(watch.read("c"), closed, "已经结束的对象不受影响");
  assert.ok(wakes > 0, "失败要交给订阅者");
  const frozen = watch.read("a");
  source.emit("update", update("a", 3, [{ operation: "set", path: "/value", value: 3 }]));
  assert.equal(watch.read("a"), frozen, "失败以后的更新不应用");
  // 认不出对象的载荷（缺 object_id）同样读不出。
  assert.doesNotThrow(() => source.emit("snapshot", { frame: { version: 9, state: {}, unavailable: {}, cold: false } }));
  assert.match(watch.read("b").failure, /^unreadable snapshot event: /);
  // 各自的新基线各自恢复。
  source.emit("snapshot", { object_id: "a", life: LIFE, frame: { version: 3, state: { value: 3, list: ["x"] }, unavailable: {}, cold: false } });
  assert.equal(watch.read("a").status, "live");
  assert.equal(watch.read("a").failure, null);
  assert.deepEqual(watch.read("a").snapshot.state, { value: 3, list: ["x"] });
  assert.equal(watch.read("b").status, "failed", "b 等自己的新基线");
  source.emit("snapshot", snapshot("b", 4, 2));
  assert.equal(watch.read("b").status, "live");
});

// Hypermorph 的“同一个身份，先后几生”：同一个身份关了又开时，旧一生的收尾与新一生的帧在同一条流里依次到达。
const LATER = Object.freeze({ runtime: "r", order: 2 });

test("a closed entry keeps the final state of its life: a later life brought in by a declaration in flight does not overwrite it", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  source.emit("update", update("a", 1, [{ operation: "set", path: "/value", value: 2 }]));
  source.emit("snapshot", snapshot("a", 1, 2));
  source.emit("closed", { object_id: "a", life: LIFE });
  // 服务端在 closed 之后才处理一份还列着 a 的在途声明，加进了同名的新对象。
  source.emit("snapshot", snapshot("a", 0, 7, LATER));
  source.emit("update", update("a", 1, [{ operation: "set", path: "/value", value: 8 }], LATER));
  source.emit("removed", { object_id: "a", life: LATER });
  const entry = watch.read("a");
  assert.equal(entry.status, "closed");
  assert.deepEqual(entry.snapshot.state, { value: 2 });
  assert.deepEqual(entry.life, LIFE);
  assert.equal(entry.failure, null);
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"], []]);
});

test("a new holder replacing an ended one in the same turn as closed declares the identity again and gets the later life", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const old = watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 0, 1));
  // 结束与换面板在同一轮：服务端已经把 a 移出组，新的持有必须再声明一次。
  source.emit("closed", { object_id: "a", life: LIFE });
  old.release();
  watch.hold("a");
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["a"], ["a"]]);
  source.emit("snapshot", snapshot("a", 0, 7, LATER));
  assert.deepEqual(seen(watch, "a"), { snapshot: { version: 0, state: { value: 7 }, unavailable: {}, cold: false }, status: "live" });
  assert.deepEqual(watch.read("a").life, LATER);
});

test("an entry still open takes the baseline of a later life after a reconnect, and says so in its life", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  source.emit("snapshot", snapshot("a", 3, 1));
  source.drop();
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  // 断线期间 a 关了又开：新连接上的基线属于更晚的一生。
  source.emit("snapshot", snapshot("a", 0, 9, LATER));
  const entry = watch.read("a");
  assert.equal(entry.status, "live");
  assert.deepEqual(entry.life, LATER);
  assert.deepEqual(entry.snapshot.state, { value: 9 });
  // 旧一生迟到的结束不改变已经接上新一生的条目；同一生的更新照常接上。
  source.emit("closed", { object_id: "a", life: LIFE });
  assert.equal(watch.read("a").status, "live");
  source.emit("update", update("a", 1, [{ operation: "set", path: "/value", value: 10 }], LATER));
  assert.deepEqual(watch.read("a").snapshot.state, { value: 10 });
});

test("the directory is held like an object: it joins the declaration while held and arrives on the same stream", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  assert.equal(watch.directory, null);
  const first = watch.holdDirectory();
  const second = watch.holdDirectory();
  watch.hold("a");
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w1", objects: ["a"], paused: [], directory: true });
  assert.equal(watch.declaration.directory, true);
  const listed = [{ object_id: "a", name: "Counter", life: LIFE }];
  source.emit("directory", listed);
  const directory = watch.directory;
  assert.deepEqual(directory, listed);
  assert.ok(Object.isFrozen(directory) && Object.isFrozen(directory[0]));
  // 断线以后到新的一份到达之前没有目录。
  source.drop();
  assert.equal(watch.directory, null);
  source.emit("opened", { watch: "w2" });
  await fake.nextPut();
  source.emit("directory", listed);
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w2", objects: ["a"], paused: [], directory: true });
  // 确认移出以后再持有，服务端重新交出此刻的一份。
  first.release();
  first.release();
  await fake.settle();
  assert.equal(fake.declarations.at(-1).directory, true);
  second.release();
  await fake.settle();
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w2", objects: ["a"], paused: [] });
  assert.equal(watch.directory, null);
  assert.equal(watch.declaration.directory, false);
  watch.holdDirectory();
  await fake.settle();
  assert.equal(fake.declarations.at(-1).directory, true);
  assert.equal(watch.directory, null);
  source.emit("directory", []);
  assert.deepEqual(watch.directory, []);
});

test("released and held again in one tick, the directory keeps its value without another declaration", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const first = watch.holdDirectory();
  await fake.settle();
  source.emit("directory", [{ object_id: "a", name: "Counter", life: LIFE }]);
  const value = watch.directory;
  const sent = fake.declarations.length;

  first.release();
  assert.equal(watch.directory, null);
  watch.holdDirectory();
  await fake.settle();
  assert.equal(fake.declarations.length, sent);
  assert.equal(watch.directory, value);
});

test("held again while its removal is in flight, the directory resets on acceptance and takes the next value", { timeout: 5000 }, async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const first = watch.holdDirectory();
  await fake.settle();
  source.emit("directory", []);
  first.release();
  await fake.nextPut();
  assert.equal(fake.declarations.at(-1).directory, undefined);

  const latest = [{ object_id: "a", name: "Counter", life: LIFE }];
  source.emit("directory", latest);
  assert.equal(watch.directory, null);
  watch.holdDirectory();
  assert.deepEqual(watch.directory, latest);

  fake.pending.shift()();
  await fake.nextPut();
  assert.deepEqual(fake.declarations.map((request) => request.directory ?? false), [true, false, true]);
  assert.equal(watch.directory, null);
  source.emit("directory", []);
  await fake.settle();
  assert.deepEqual(watch.directory, []);
});

test("a late directory after a confirmed removal does not reach the next holder", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const first = watch.holdDirectory();
  await fake.settle();
  source.emit("directory", []);
  first.release();
  await fake.settle();

  source.emit("directory", [{ object_id: "a", name: "Counter", life: LIFE }]);
  assert.equal(watch.directory, null);
  watch.holdDirectory();
  assert.equal(watch.directory, null);
  await fake.settle();
  source.emit("directory", []);
  assert.deepEqual(watch.directory, []);
});

test("an unknown directory removal keeps taking frames until the retry confirms the group", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch, source } = opened(fake);
  t.after(() => watch.close());
  const first = watch.holdDirectory();
  await fake.settle();
  source.emit("directory", []);
  fake.answer(() => { throw new Error("no receipt"); });
  first.release();
  await fake.settle();
  assert.equal(watch.failure?.status, 0);

  const latest = [{ object_id: "a", name: "Counter", life: LIFE }];
  source.emit("directory", latest);
  assert.equal(watch.directory, null);
  watch.holdDirectory();
  assert.deepEqual(watch.directory, latest);
  assert.deepEqual(fake.declarations.map((request) => request.directory ?? false), [true, false]);

  fake.answer(accepted);
  t.mock.timers.tick(50);
  await fake.settle();
  assert.deepEqual(fake.declarations.map((request) => request.directory ?? false), [true, false, true]);
  assert.equal(watch.failure, null);
  assert.deepEqual(watch.directory, latest);
});

test("an unknown directory addition can deliver its only baseline before the retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch, source } = opened(fake);
  t.after(() => watch.close());
  fake.answer(() => { throw new Error("no receipt"); });
  watch.holdDirectory();
  await fake.settle();
  assert.equal(watch.failure?.status, 0);
  source.emit("directory", []);
  fake.answer(accepted);
  t.mock.timers.tick(50);
  await fake.settle();
  assert.deepEqual(fake.declarations.map((request) => request.directory), [true, true]);
  assert.deepEqual(watch.directory, []);
});

test("a rejected removal does not stop directory frames", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  const first = watch.holdDirectory();
  await fake.settle();
  source.emit("directory", []);
  fake.answer(() => refused(400, { identifier: "hypermorph.http.application.WatchDeclarationError", message: "no" }));
  first.release();
  await fake.settle();
  assert.equal(watch.failure?.status, 400);
  const latest = [{ object_id: "a", name: "Counter", life: LIFE }];
  source.emit("directory", latest);
  watch.holdDirectory();
  assert.deepEqual(watch.directory, latest);
  fake.answer(accepted);
  await fake.settle();
  assert.deepEqual(watch.directory, latest);
});

// Hypermorph 的“页面跨过一次重启”：服务重启的那几百毫秒里，挡在中间的代理回 502，浏览器放弃这条连接。

test("a stream the browser gave up on is opened again with backoff and declares from an empty group", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  await fake.settle();
  assert.equal(fake.declarations.length, 1);
  source.refuse();
  assert.equal(watch.connection, "connecting");
  assert.equal(FakeSource.last, source);
  t.mock.timers.tick(49);
  assert.equal(FakeSource.last, source);
  t.mock.timers.tick(1);
  const second = FakeSource.last;
  assert.notEqual(second, source);
  assert.equal(second.url, "http://desk/objects/watch");
  // 新的这一条也被拒：下一次等得更久。
  second.refuse();
  t.mock.timers.tick(99);
  assert.equal(FakeSource.last, second);
  t.mock.timers.tick(1);
  const third = FakeSource.last;
  assert.notEqual(third, second);
  third.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.equal(watch.connection, "open");
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w2", objects: ["a"], paused: [] });
  // 连上以后间隔回到最短。
  third.refuse();
  t.mock.timers.tick(50);
  assert.notEqual(FakeSource.last, third);
  watch.close();
});

test("closing the page or ended stops the rebuilding", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fake = server();
  const { watch, source } = opened(fake);
  source.refuse();
  watch.close();
  t.mock.timers.tick(5000);
  assert.equal(FakeSource.last, source);
  const other = opened(fake);
  other.source.emit("ended", {});
  // ended 以后浏览器报的错误不是断线：不再新建连接。
  other.source.onerror();
  t.mock.timers.tick(5000);
  assert.equal(FakeSource.last, other.source);
  assert.equal(other.watch.connection, "ended");
});

test("a declaration that comes back after ended leaves no failure behind", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  watch.hold("a");
  // 声明在途时服务结束：ended 先到，在途的 PUT 随后撞上正在关闭的服务。
  fake.answer(() => {
    throw new TypeError("connection reset");
  });
  await Promise.resolve();
  source.emit("ended", {});
  await fake.settle();
  assert.equal(fake.declarations.length, 1);
  assert.equal(watch.failure, null);
  assert.equal(watch.read("a").status, "closed");
});

// 服务端说声明里有的身份此刻没有打开（Hypermorph 的“声明里有的身份没有打开”）：它们停在 absent，别的条目照常。
const absentAnswer = (...ids) => () => new Response(JSON.stringify({ absent: ids }), { status: 200, headers: { "content-type": "application/json" } });

test("an absent identity gets its own status; the others go live and it leaves later declarations", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  fake.answer(absentAnswer("mint"));
  watch.hold("fern");
  watch.hold("mint");
  await fake.settle();
  assert.equal(watch.read("mint").status, "absent");
  assert.equal(watch.failure, null);
  source.emit("snapshot", snapshot("fern", 0, 1));
  assert.equal(watch.read("fern").status, "live");
  fake.answer(accepted);
  // 没有别的变化时不为去掉 mint 再发一份。
  await fake.settle();
  assert.equal(fake.declarations.length, 1);
  watch.hold("sage");
  await fake.settle();
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["fern", "mint"], ["fern", "sage"]]);
  assert.deepEqual(watch.declaration.objects, ["fern", "sage"]);
});

test("releasing and holding an absent identity again asks again", async () => {
  const fake = server();
  const { watch } = opened(fake);
  fake.answer(absentAnswer("mint"));
  const held = watch.hold("mint");
  await fake.settle();
  assert.equal(watch.read("mint").status, "absent");
  held.release();
  assert.equal(watch.read("mint").status, "unwatched");
  fake.answer(accepted);
  watch.hold("mint");
  await fake.settle();
  assert.equal(watch.read("mint").status, "connecting");
  assert.deepEqual(fake.declarations.map(({ objects }) => objects), [["mint"], ["mint"]]);
});

test("a new observation asks again about identities the old one found absent", async () => {
  const fake = server();
  const { watch, source } = opened(fake);
  fake.answer(absentAnswer("mint"));
  watch.hold("mint");
  await fake.settle();
  assert.equal(watch.read("mint").status, "absent");
  fake.answer(accepted);
  source.drop();
  source.emit("opened", { watch: "w2" });
  await fake.settle();
  assert.equal(watch.read("mint").status, "connecting");
  assert.deepEqual(fake.declarations.at(-1), { url: "http://desk/objects/watch/w2", objects: ["mint"], paused: [] });
});

test("an answer in flight does not mark an identity held again after it was sent", async () => {
  const fake = server();
  const { watch } = opened(fake);
  fake.answer(absentAnswer("mint"));
  const first = watch.hold("mint");
  await new Promise((done) => queueMicrotask(done));
  assert.equal(fake.declarations.length, 1);
  first.release();
  watch.hold("mint");
  fake.answer(absentAnswer("mint"));
  // 第一份回答到：mint 是在它发出以后重新持有的，不算；接着再问一次。
  while (fake.pending.length) fake.pending.shift()();
  await new Promise((done) => setImmediate(done));
  assert.notEqual(watch.read("mint").status, "absent");
  assert.equal(fake.declarations.length, 2);
  await fake.settle();
  assert.equal(watch.read("mint").status, "absent");
});

test("an identity released while its answer was in flight is forgotten", async () => {
  const fake = server();
  const { watch } = opened(fake);
  fake.answer(absentAnswer("mint"));
  const held = watch.hold("mint");
  await new Promise((done) => queueMicrotask(done));
  held.release();
  await fake.settle();
  assert.equal(watch.read("mint").status, "unwatched");
  fake.answer(accepted);
  watch.hold("mint");
  await fake.settle();
  assert.equal(watch.read("mint").status, "connecting");
  assert.deepEqual(fake.declarations.at(-1).objects, ["mint"]);
});
