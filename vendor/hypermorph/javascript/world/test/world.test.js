import test from "node:test";
import assert from "node:assert/strict";
import { openObjectWatch, invokeCommand, RemoteCommandError } from "../../state/index.js";
import { openWorld, Refusal } from "../index.js";
import { serve } from "../serve.js";
import { isProtocolUrl, routeProtocol } from "../route.js";

// 世界自己的行为：它与真服务器说的一样，由 Python 一侧对着真的 RuntimeServer 守着（tests/clients/test_world_against_the_server.py）；
// 这里只看用例的词各做了什么。描述照 ProjectionSpec 的 descriptors= 写出的样子手写：一个有默认值的字段、一个必填的字段、
// 一条带参数的命令。
const DESK = {
  object_id: null, life: null, name: "Desk", qualname: "Desk", module: "app.domain", description: null, docstring: null,
  explanation: null, errors: [], schema_definitions: {}, cold: false, contract: "c",
  fields: [
    { name: "count", type: "int", update_mode: "replace", metadata: [], value_schema: { type: "integer" }, default: 0 },
    { name: "title", type: "str", update_mode: "replace", metadata: [], value_schema: { type: "string" } },
  ],
  commands: [
    {
      name: "add", return_type: "int", return_schema: { type: "integer" }, raises: [],
      parameters: [{ name: "by", type: "int", kind: "KEYWORD_ONLY", required: false, default: 1, value_schema: { type: "integer" } }],
    },
  ],
};

const settle = () => new Promise((done) => setTimeout(done, 20));
function until(watch, check) {
  return new Promise((done) => {
    const look = () => {
      if (check()) {
        stop();
        done();
      }
    };
    const stop = watch.subscribe(look);
    look();
  });
}
const watching = (world) => openObjectWatch({ baseUrl: "http://world.test", EventSource: world.EventSource, fetch: world.fetch });

test("open checks the state against the class descriptor", () => {
  const world = openWorld();
  assert.throws(() => world.open("d", DESK), /Desk\.title has no default: give it a value/);
  assert.throws(() => world.open("d", DESK, { state: { title: "t", colour: 1 } }), /Desk has no field colour/);
  assert.throws(() => world.open("d", DESK, { state: { title: "t" }, unavailable: { nope: "x" } }), /Desk has no command nope/);
  assert.throws(() => world.open("d", { ...DESK, object_id: "d" }, { state: { title: "t" } }), /class descriptor/);
  const desk = world.open("d", DESK, { state: { title: "t" } });
  assert.deepEqual(desk.state, { count: 0, title: "t" });
  assert.throws(() => world.open("d", DESK, { state: { title: "t" } }), /already open/);
});

test("a page sees what the test says, and a command handler makes one commit", async () => {
  const world = openWorld();
  const desk = world.open("d", DESK, { state: { title: "t" } });
  desk.on("add", ({ by }, { object }) => {
    object.set({ count: object.state.count + by });
    object.set({ title: `+${by}` });
    return object.state.count;
  });
  const watch = watching(world);
  watch.hold("d");
  await until(watch, () => watch.read("d").status === "live");
  desk.set({ count: 5 });
  await until(watch, () => watch.read("d").snapshot.state.count === 5);
  const before = watch.read("d").snapshot.version;
  assert.deepEqual(await invokeCommand("d", "add", { by: 2 }, { baseUrl: "http://world.test", fetch: world.fetch }), { value: 7 });
  await until(watch, () => watch.read("d").snapshot.state.count === 7);
  // 处理函数里的两次 set 是这一条命令的一次提交：版本只进一。
  assert.equal(watch.read("d").snapshot.version, before + 1);
  assert.deepEqual(watch.read("d").snapshot.state, { count: 7, title: "+2" });
  assert.deepEqual(world.calls, [{ objectId: "d", name: "add", values: { by: 2 }, caller: null }]);
  watch.close();
});

test("commands are refused the way the server refuses them, and an unscripted one is unanswered", async () => {
  const world = openWorld();
  const desk = world.open("d", DESK, { state: { title: "t" }, unavailable: { add: "满了" } });
  const call = (values) => invokeCommand("d", "add", values, { baseUrl: "http://world.test", fetch: world.fetch });
  const refused = async (values) => {
    try {
      await call(values);
    } catch (error) {
      assert.ok(error instanceof RemoteCommandError);
      return [error.diagnostics.status, error.identifier, error.phase, error.executed, error.committed];
    }
    assert.fail("the command was not refused");
  };
  assert.deepEqual(await refused({}), [409, "hypermorph.runtime.lifecycle.CommandUnavailableError", "admission", false, false]);
  desk.guard({});
  assert.deepEqual(await refused({ colour: 1 }), [400, "hypermorph.runtime.lifecycle.CommandArgumentsError", "admission", false, false]);
  assert.deepEqual(await refused({}), [500, "world.Unscripted", "execution", true, false]);
  assert.deepEqual(world.unanswered, ["command d.add"]);
  desk.on("add", ({ by }, { object }) => {
    object.set({ count: 99 });
    throw new Refusal("不加了", { identifier: "app.domain.FullError" });
  });
  assert.deepEqual(await refused({ by: 1 }), [422, "app.domain.FullError", "execution", true, false]);
  // 拒绝了的那一次，处理函数里的改动不提交。
  assert.equal(desk.state.count, 0);
});

test("a handler that throws by mistake answers 500 like an undeclared error, commits nothing, and is not silently green", async () => {
  const world = openWorld();
  const desk = world.open("d", DESK, { state: { title: "t" } });
  desk.on("add", (_values, { object }) => {
    object.set({ count: 5 });
    throw new TypeError("手滑了");
  });
  const watch = watching(world);
  watch.hold("d");
  await until(watch, () => watch.read("d").status === "live");
  for (const path of ["/commands", "/commands/result"]) {
    const response = await world.fetch(path, { method: "POST", body: JSON.stringify({ object_id: "d", name: "add" }) });
    assert.equal(response.status, 500);
    const { error } = await response.json();
    assert.deepEqual([error.identifier, error.message, error.phase, error.executed, error.committed], ["world.TypeError", "手滑了", "execution", true, false]);
  }
  // 处理函数里的改动不提交：真服务器同样回滚这一条命令的事务。
  assert.equal(desk.state.count, 0);
  assert.equal(watch.read("d").snapshot.version, 0);
  assert.deepEqual(world.unanswered, ["command d.add threw TypeError: 手滑了", "command d.add threw TypeError: 手滑了"]);
  watch.close();
});

test("the HTTP face answers a handler that throws by mistake and keeps serving", async () => {
  const world = openWorld();
  world.open("d", DESK, { state: { title: "t" } }).on("add", () => {
    throw new Error("手滑了");
  });
  const face = await serve(world);
  try {
    const response = await fetch(`${face.origin}/commands`, { method: "POST", body: JSON.stringify({ object_id: "d", name: "add" }) });
    assert.equal(response.status, 500);
    assert.equal((await response.json()).error.identifier, "world.Error");
    assert.equal((await fetch(`${face.origin}/objects`)).status, 200);
  } finally {
    await face.close();
  }
});

test("a cut stream reconnects and resumes from the version the page holds", async () => {
  const world = openWorld();
  const desk = world.open("d", DESK, { state: { title: "t" } });
  const watch = watching(world);
  watch.hold("d");
  await until(watch, () => watch.read("d").status === "live");
  desk.set({ count: 1 });
  await until(watch, () => watch.read("d").snapshot.state.count === 1);
  world.cut();
  await until(watch, () => watch.read("d").status === "connecting");
  await until(watch, () => watch.read("d").status === "live");
  // 手里正是此刻的版本：带着 since 回来，交一份空的续接确认，不是基线。
  const last = world.declarations.at(-1);
  assert.equal(last.since.d.version, desk.snapshot.version);
  assert.equal(watch.read("d").frame.kind, "update");
  desk.set({ count: 2 });
  await until(watch, () => watch.read("d").snapshot.state.count === 2);
  watch.close();
});

test("end closes every object and the stream; start opens a new runtime whose lives count from one", async () => {
  const world = openWorld({ runtime: "r" });
  const first = world.open("d", DESK, { state: { title: "t" } });
  assert.deepEqual(first.life, { runtime: "r-1", order: 1 });
  const watch = watching(world);
  watch.hold("d");
  await until(watch, () => watch.read("d").status === "live");
  world.end();
  await until(watch, () => watch.read("d").status === "closed" && watch.connection === "ended");
  assert.equal(world.up, false);
  await assert.rejects(world.fetch("/objects"), TypeError);
  assert.throws(() => world.open("d", DESK, { state: { title: "t" } }), /start\(\) first/);
  world.start();
  assert.deepEqual(world.open("d", DESK, { state: { title: "u" } }).life, { runtime: "r-2", order: 1 });
});

test("kill drops the stream without ended and the objects go with the runtime", async () => {
  const world = openWorld();
  world.open("d", DESK, { state: { title: "t" } });
  const watch = watching(world);
  watch.hold("d");
  await until(watch, () => watch.read("d").status === "live");
  world.kill();
  await until(watch, () => watch.read("d").status === "connecting");
  assert.equal(world.object("d"), undefined);
  assert.equal(world.up, false);
  world.start();
  world.open("d", DESK, { state: { title: "after" } });
  await until(watch, () => watch.read("d").snapshot?.state.title === "after");
  assert.equal(watch.read("d").life.runtime, world.runtime);
  watch.close();
});

test("paths the world does not answer are unanswered and 404", async () => {
  const world = openWorld();
  const response = await world.fetch("/objects/directory");
  assert.equal(response.status, 404);
  assert.deepEqual(world.unanswered, ["GET /objects/directory"]);
});

test("the HTTP face serves the same world to a real fetch and a real EventSource stream", async () => {
  const world = openWorld();
  const desk = world.open("d", DESK, { state: { title: "t" } });
  const face = await serve(world);
  try {
    const listed = await (await fetch(`${face.origin}/objects`)).json();
    assert.deepEqual(listed.map((item) => [item.object_id, item.life]), [["d", desk.life]]);
    const stream = await fetch(`${face.origin}/objects/watch`);
    assert.equal(stream.headers.get("content-type"), "text/event-stream; charset=utf-8");
    const reader = stream.body.pipeThrough(new TextDecoderStream()).getReader();
    const { value } = await reader.read();
    assert.match(value, /^event: opened\ndata: \{"watch":".+"\}\n\n$/);
    await reader.cancel();
    await settle();
    assert.equal(world.streams, 0);
  } finally {
    await face.close();
  }
});

test("only the protocol's first path segments are rerouted, path and query kept", async () => {
  assert.equal(isProtocolUrl("http://app.test/objects/watch"), true);
  assert.equal(isProtocolUrl(new URL("http://app.test/object/descriptor?object_id=a")), true);
  assert.equal(isProtocolUrl("http://app.test/commands"), true);
  assert.equal(isProtocolUrl("http://app.test/kernels/1/cells/2/page"), false);
  assert.equal(isProtocolUrl("http://app.test/assets/index.js"), false);
  assert.equal(isProtocolUrl("http://app.test/objectsx"), false);
  const routed = [];
  const context = {
    async route(match, handler) {
      for (const address of ["http://app.test/object/descriptor?object_id=a%2Fb", "http://app.test/"]) {
        if (match(new URL(address))) await handler({ request: () => ({ url: () => address }), continue: async ({ url }) => routed.push(url) });
      }
    },
  };
  await routeProtocol(context, "http://[::1]:9");
  assert.deepEqual(routed, ["http://[::1]:9/object/descriptor?object_id=a%2Fb"]);
});
