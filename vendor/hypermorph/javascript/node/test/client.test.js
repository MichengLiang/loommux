import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { NodeClient, ObjectHandle, ObservationLostError, handleMemberNames } from "../index.js";

const descriptor = {
  object_id: "desk-1", name: "QueueDesk", qualname: "QueueDesk", module: "example",
  description: null, fields: [], commands: ["enqueue", "snapshot", "then"].map((name) => ({
    name, return_type: "object", description: null,
    parameters: name === "enqueue" ? [{ name: "label", type: "str", kind: "positional_or_keyword" }] : [],
  })),
  contract: "contract-of-desk",
};

test("descriptor commands are projected without losing explicit collision calls", async () => {
  const calls = [];
  const client = new NodeClient("http://test/", {
    fetchImpl: async function (url, options) {
      assert.equal(this, globalThis);
      calls.push({ url, options });
      return Response.json(new URL(url).pathname === "/object/descriptor" ? descriptor : { value: "item-1" });
    },
  });
  const handle = await client.get("desk-1");
  assert.equal(await handle.enqueue({ label: "项目" }), "item-1");
  assert.ok(Object.keys(handle).includes("enqueue"));
  await handle.invoke("snapshot");
  await handle.invoke("then");
  assert.deepEqual(JSON.parse(calls[1].options.body), { object_id: "desk-1", name: "enqueue", values: { label: "项目" } });
  await assert.rejects(handle.invoke("_on_tick"), /not a public command/);
  client.close();
  await assert.rejects(handle.snapshot(), /closed/);
});

test("handle member names are exactly the names that shadow commands on the handle", async () => {
  // Hypermorph#009：清单从运行时推出；列出的名字都被句柄自己占着，命令只能经 invoke 调用，
  // 没列出的名字（包括句柄的内部状态 client、commandNames）照常成为命令方法。
  const members = handleMemberNames();
  const free = ["client", "commandNames", "ping"];
  const names = [...members, ...free];
  const posted = [];
  const paths = [];
  const client = new NodeClient("http://test", {
    fetchImpl: async (url, options) => {
      const { pathname } = new URL(url);
      if (pathname === "/commands" || pathname === "/commands/result") {
        posted.push(JSON.parse(options.body).name);
        paths.push(pathname);
        return Response.json(pathname === "/commands" ? { value: "ran" } : { object_id: "desk-1", value: "ran" });
      }
      return Response.json({ ...descriptor, commands: names.map((name) => ({ name, return_type: "object", description: null, parameters: [] })) });
    },
  });
  const handle = await client.get("desk-1");
  for (const name of free) assert.equal(await handle[name](), "ran");
  assert.deepEqual(posted, free);
  // Proxy 对 in 为真的名字交出句柄自己的成员；then 单独挡下。
  for (const name of members) {
    if (name === "then") assert.equal(handle.then, undefined);
    else assert.ok(name in handle, name);
  }
  assert.equal(handle.toString(), "[object Object]");
  assert.deepEqual(posted, free);
  await handle.invoke("toString");
  assert.equal(posted.at(-1), "toString");
  // 命令方法只要业务值，走 /commands；invoke 交回完整提交，走 /commands/result。
  assert.deepEqual(paths, [...free.map(() => "/commands"), "/commands/result"]);
  assert.deepEqual(JSON.parse(await readFile(new URL("../handle-members.json", import.meta.url), "utf8")), members);
  client.close();
});

test("the client declares its caller once and every command carries it", async () => {
  const bodies = [];
  const fetchImpl = async (url, options) => {
    if (new URL(url).pathname === "/commands") bodies.push(JSON.parse(options.body));
    return Response.json(new URL(url).pathname === "/object/descriptor" ? descriptor : { value: null });
  };
  const named = new NodeClient("http://test", { fetchImpl, caller: "小亮" });
  const anonymous = new NodeClient("http://test", { fetchImpl });
  try {
    await (await named.get("desk-1")).enqueue({ label: "署名" });
    await (await anonymous.get("desk-1")).enqueue({ label: "不署名" });
    assert.equal(bodies[0].caller, "小亮");
    assert.ok(!Object.hasOwn(bodies[1], "caller"));
  } finally {
    named.close();
    anonymous.close();
  }
});

test("application contracts are checked before handing out a typed handle", async () => {
  const client = new NodeClient("http://test", {
    fetchImpl: async () => Response.json(descriptor),
  });
  // 规范化只在 Python：服务端描述与生成的句柄各带一个标识，这里只比较字符串。
  const handle = await client.get("desk-1", { asType: { contract: "contract-of-desk" } });
  assert.equal(handle.objectId, "desk-1");
  await assert.rejects(
    client.get("desk-1", { asType: { contract: "contract-of-another-desk" } }), /does not match/,
  );
  client.close();
});

test("commands take one object of arguments by name, sent as values for the server to bind", async () => {
  const calls = [];
  const typed = { ...descriptor, commands: [
    { name: "compose", return_type: "str", parameters: [
      { name: "value", type: "str", kind: "positional_or_keyword" },
      { name: "suffix", type: "str", kind: "keyword_only" },
    ] },
    { name: "collect", return_type: "int", parameters: [
      { name: "first", type: "int", kind: "positional_only" },
      { name: "values", type: "int", kind: "var_positional" },
      { name: "scale", type: "int", kind: "keyword_only", required: false, default: 2 },
    ] },
    { name: "configure", return_type: "None", parameters: [
      { name: "params", type: "dict", kind: "positional_or_keyword", required: false, default: null },
      { name: "label", type: "str", kind: "positional_or_keyword", required: false, default: null },
    ] },
  ] };
  const client = new NodeClient("http://test", {
    fetchImpl: async (url, options) => {
      if (/\/commands(\/result)?$/.test(url)) {
        calls.push(JSON.parse(options.body));
        return Response.json({ value: "done" });
      }
      return Response.json(typed);
    },
  });
  const handle = await client.get("desk-1");
  assert.equal(await handle.compose({ value: "a", suffix: "!" }), "done");
  assert.deepEqual(calls[0], { object_id: "desk-1", name: "compose", values: { value: "a", suffix: "!" } });
  await handle.collect({ first: 1, values: [2, 3], scale: 3 });
  assert.deepEqual(calls[1].values, { first: 1, values: [2, 3], scale: 3 });
  // 值本身是对象的参数原样是它的值：对象里只有参数名。
  await handle.configure({ params: { label: "不是 label 参数" } });
  assert.deepEqual(calls[2].values, { params: { label: "不是 label 参数" } });
  // 按位置传，命令插进一个参数就会错位，所以直接拒绝；写错的参数名由服务端拒绝（tests/http/test_command_values.py）。
  await assert.rejects(handle.compose("a", { suffix: "!" }), /takes one object of arguments by name/);
  await assert.rejects(handle.configure(null), /takes one object of arguments by name/);
  assert.equal(calls.length, 3);
  await handle.invoke("compose", { value: "b" });
  assert.deepEqual(calls[3], { object_id: "desk-1", name: "compose", values: { value: "b" } });
  client.close();
});

test("object identity is query or JSON data rather than a URL path segment", async () => {
  const objectId = "书桌 主台 /?#+%";
  const calls = [];
  const client = new NodeClient("http://test", {
    fetchImpl: async (url, options) => {
      calls.push({ url: new URL(url), options });
      return Response.json({ ...descriptor, object_id: objectId });
    },
  });
  try {
    const handle = await client.get(objectId);
    await handle.snapshot();
    await handle.invoke("enqueue", { label: "项目" });
    assert.equal(calls[0].url.pathname, "/object/descriptor");
    assert.equal(calls[0].url.searchParams.get("object_id"), objectId);
    assert.equal(calls[1].url.searchParams.get("object_id"), objectId);
    assert.equal(calls[2].url.pathname, "/commands/result");
    assert.equal(JSON.parse(calls[2].options.body).object_id, objectId);
  } finally {
    client.close();
  }
});

test("parser handles CRLF, multiline data and UTF-8 split across byte chunks", async () => {
  const payload = ': comment\r\nevent: snapshot\r\ndata: {"version":0,\r\ndata: "state":{"text":"你好"},"unavailable":{"go":"还不行"},"cold":false}\r\n\r\n'
    + 'event: update\ndata: {"since":0,"version":1,"operations":[{"operation":"append","path":"/text","value":"，小亮"}]}\n\n'
    + 'event: heartbeat\ndata: ignored\n\n'
    + 'event: snapshot\ndata: {"version":7,"state":{"text":"新基线"},"unavailable":{},"cold":false}\n\n'
    + 'event: closed\ndata: {}\n\n';
  const bytes = new TextEncoder().encode(payload);
  const stream = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const client = new NodeClient("http://test", { fetchImpl: async () => new Response(stream) });
  const handle = new ObjectHandle(client, descriptor);
  const states = [];
  for await (const state of handle.states()) states.push(state);
  assert.deepEqual(states, [
    { version: 0, state: { text: "你好" }, unavailable: { go: "还不行" }, cold: false },
    { version: 1, state: { text: "你好，小亮" }, unavailable: { go: "还不行" }, cold: false },
    { version: 7, state: { text: "新基线" }, unavailable: {}, cold: false },
  ]);
  client.close();
});

test("breaking observation cancels the upstream body", async () => {
  let cancelled = false;
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('event: snapshot\ndata: {"version":0,"state":{},"unavailable":{},"cold":false}\n\n'));
    },
    cancel() { cancelled = true; },
  });
  const client = new NodeClient("http://test", { fetchImpl: async () => new Response(stream) });
  const handle = new ObjectHandle(client, descriptor);
  for await (const state of handle.states()) {
    assert.equal(state.version, 0);
    break;
  }
  assert.equal(cancelled, true);
  client.close();
});

test("HTTP and protocol failures remain failures", async () => {
  const failed = new NodeClient("http://test", { fetchImpl: async () => new Response("failed", { status: 503 }) });
  await assert.rejects(failed.get("desk-1"), /503/);
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('event: update\ndata: {"since":0,"version":1,"operations":[]}\n\n'));
      controller.close();
    },
  });
  const malformed = new NodeClient("http://test", { fetchImpl: async () => new Response(stream) });
  await assert.rejects(new ObjectHandle(malformed, descriptor).states().next(), /initial snapshot/);
  failed.close();
  malformed.close();
});

test("closing a client interrupts a pending read and releases a real HTTP connection", async () => {
  let disconnected;
  const closed = new Promise((resolve) => { disconnected = resolve; });
  const server = createServer((request, response) => {
    response.writeHead(200, { "content-type": "text/event-stream" });
    response.write('event: snapshot\ndata: {"version":0,"state":{},"unavailable":{},"cold":false}\n\n');
    request.on("close", disconnected);
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const client = new NodeClient(`http://127.0.0.1:${server.address().port}`);
  try {
    const states = new ObjectHandle(client, descriptor).states();
    await states.next();
    const pending = states.next();
    client.close();
    assert.deepEqual(await pending, { done: true, value: undefined });
    await closed;
  } finally {
    client.close();
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
  }
});

test("simultaneous client closure does not hide an unrelated observation failure", async () => {
  const failure = new Error("application failure");
  const client = new NodeClient("http://test", {
    fetchImpl: async () => {
      client.close();
      throw failure;
    },
  });
  await assert.rejects(new ObjectHandle(client, descriptor).frames().next(), (error) => error === failure);
});

test("a stream that ends without closed is a lost observation, not a finished one", async () => {
  // 只有 closed 说对象关了；服务端停了传输时，响应干净地结束却没有终止事件，对象可能还在。
  const server = createServer((request, response) => {
    response.writeHead(200, { "content-type": "text/event-stream" });
    response.end('event: snapshot\ndata: {"version":0,"state":{},"unavailable":{},"cold":false}\n\n');
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const client = new NodeClient(`http://127.0.0.1:${server.address().port}`);
  try {
    const observed = [];
    await assert.rejects(
      (async () => { for await (const state of new ObjectHandle(client, descriptor).states()) observed.push(state); })(),
      ObservationLostError,
    );
    assert.deepEqual(observed, [{ version: 0, state: {}, unavailable: {}, cold: false }]);
  } finally {
    client.close();
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
  }
});

test("a body read that fails mid-stream is a lost observation carrying the transport failure", async () => {
  // 与 Python 同一句话：传输在对象结束之前断了。断在读到一半时，原错误放在 cause 里。
  const server = createServer((request, response) => {
    response.writeHead(200, { "content-type": "text/event-stream" });
    response.write('event: snapshot\ndata: {"version":0,"state":{},"unavailable":{},"cold":false}\n\n', () => request.socket.destroy());
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const client = new NodeClient(`http://127.0.0.1:${server.address().port}`);
  try {
    const observed = [];
    await assert.rejects(
      (async () => { for await (const state of new ObjectHandle(client, descriptor).states()) observed.push(state); })(),
      (error) => error instanceof ObservationLostError && error.cause !== undefined,
    );
    assert.deepEqual(observed, [{ version: 0, state: {}, unavailable: {}, cold: false }]);
  } finally {
    client.close();
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
  }
});

test("the directory yields each listing and ends when the Runtime ends", async () => {
  const life = { runtime: "r", order: 1 };
  const listed = [{ ...descriptor, life }];
  const stream = new ReadableStream({
    start(controller) {
      const encode = (text) => controller.enqueue(new TextEncoder().encode(text));
      encode(`event: directory\ndata: ${JSON.stringify(listed)}\n\n`);
      encode("event: directory\ndata: []\n\n");
      encode("event: ended\ndata: {}\n\n");
      controller.close();
    },
  });
  let requested;
  const client = new NodeClient("http://test", {
    fetchImpl: async (url) => {
      requested = url;
      return new Response(stream);
    },
  });
  const seen = [];
  for await (const directory of client.directory()) seen.push(directory);
  assert.equal(requested, "http://test/objects/directory");
  assert.deepEqual(seen, [listed, []]);
  client.close();
});

test("a directory stream that ends without ended is a lost observation", async () => {
  // 只有 ended 说 Runtime 结束了；没有它的 EOF 是传输结束，Runtime 可能还在。
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode("event: directory\ndata: []\n\n"));
      controller.close();
    },
  });
  const client = new NodeClient("http://test", { fetchImpl: async () => new Response(stream) });
  const seen = [];
  await assert.rejects(
    (async () => { for await (const directory of client.directory()) seen.push(directory); })(),
    ObservationLostError,
  );
  assert.deepEqual(seen, [[]]);
  client.close();
});

test("UTF-8 BOM and Unicode text separators retain their SSE meaning", async () => {
  const text = "前\u0085中\u2028段\u2029后\ufeff";
  const bytes = new TextEncoder().encode(
    `\ufeffevent: snapshot\r\ndata: ${JSON.stringify({ version: 0, state: { text }, unavailable: {}, cold: false })}\r\n\r\n`
      + "event: closed\r\ndata: {}\r\n\r\n",
  );
  const stream = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const client = new NodeClient("http://test", { fetchImpl: async () => new Response(stream) });
  try {
    const observed = [];
    for await (const state of new ObjectHandle(client, descriptor).states()) observed.push(state);
    assert.deepEqual(observed, [{ version: 0, state: { text }, unavailable: {}, cold: false }]);
  } finally {
    client.close();
  }
});
