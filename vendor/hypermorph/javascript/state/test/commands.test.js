import test from "node:test";
import assert from "node:assert/strict";
import {
  CommandResultUnknownError, PublicValueError, RemoteCommandError, errorEnvelope, invokeCommand, postCommand,
  postCommandResult,
} from "../index.js";

// 服务端 protocol/errors.py 的错误信封形状。
const envelope = {
  identifier: "signal_box.UnknownRouteError", message: "线路图中没有进路 NOPE",
  arguments: ["线路图中没有进路 NOPE"], data: {}, phase: "execution", executed: true, committed: false,
};

function recording(respond) {
  const calls = [];
  const fetch = async (url, options) => {
    calls.push({ url, options, body: JSON.parse(options.body) });
    return respond();
  };
  return { calls, fetch };
}

test("a command goes to POST /commands and returns its business value", async () => {
  const { calls, fetch } = recording(() => Response.json({ value: "set" }));
  assert.deepEqual(await postCommand({ objectId: "panel", name: "request_route", values: { route: "A-L1", train: "T1" } }, { fetch }), { value: "set" });
  assert.equal(calls[0].url, "/commands");
  assert.equal(calls[0].options.method, "POST");
  assert.deepEqual(calls[0].body, { object_id: "panel", name: "request_route", values: { route: "A-L1", train: "T1" } });
  await postCommand({ objectId: "panel", name: "go" }, { fetch, baseUrl: "http://box", caller: "小亮" });
  assert.equal(calls[1].url, "http://box/commands");
  assert.deepEqual(calls[1].body, { object_id: "panel", name: "go", values: {}, caller: "小亮" });
});

test("the whole commit comes from POST /commands/result with the same request", async () => {
  const result = { object_id: "panel", value: "set", snapshot: {}, update: {} };
  const { calls, fetch } = recording(() => Response.json(result));
  assert.deepEqual(await postCommandResult({ objectId: "panel", name: "go", values: { at: 1 } }, { fetch, baseUrl: "http://box", caller: "小亮" }), result);
  assert.equal(calls[0].url, "http://box/commands/result");
  assert.deepEqual(calls[0].body, { object_id: "panel", name: "go", values: { at: 1 }, caller: "小亮" });
  const refused = recording(() => Response.json({ detail: "rejected", error: envelope }, { status: 422 }));
  await assert.rejects(postCommandResult({ objectId: "o", name: "go" }, { fetch: refused.fetch }), (error) =>
    error instanceof RemoteCommandError && error.message === envelope.message);
});

test("a rejection reads the reason from the error envelope", async () => {
  const { fetch } = recording(() => Response.json({ detail: envelope.message, error: envelope }, { status: 422 }));
  await assert.rejects(
    postCommand({ objectId: "interlocking", name: "request_route", values: { route: "NOPE", train: "T1" } }, { fetch }),
    (error) => error instanceof RemoteCommandError && error.message === "线路图中没有进路 NOPE"
      && error.identifier === envelope.identifier && error.committed === false && error.diagnostics.status === 422,
  );
});

test("an answer that did not arrive is unknown, and the command is not retried", async () => {
  const lost = recording(() => { throw new TypeError("network"); });
  await assert.rejects(postCommand({ objectId: "o", name: "go" }, { fetch: lost.fetch }), (error) =>
    error instanceof CommandResultUnknownError && error.executed === null && error.cause.message === "network");
  assert.equal(lost.calls.length, 1);

  const gateway = recording(() => new Response("<html>bad gateway</html>", { status: 502, headers: { "content-type": "text/html" } }));
  await assert.rejects(postCommand({ objectId: "o", name: "go" }, { fetch: gateway.fetch }), (error) =>
    error instanceof CommandResultUnknownError && /HTTP 502 without an error envelope/.test(error.message));

  const unreadable = recording(() => new Response("{truncated", { headers: { "content-type": "application/json" } }));
  await assert.rejects(postCommand({ objectId: "o", name: "go" }, { fetch: unreadable.fetch }), CommandResultUnknownError);
});

test("an abort is the caller's decision and stays an abort", async () => {
  const { fetch } = recording(() => { throw new DOMException("stopped", "AbortError"); });
  await assert.rejects(postCommand({ objectId: "o", name: "go" }, { fetch }), (error) => error.name === "AbortError");
});

test("arguments that are not JSON values fail before anything is sent", async () => {
  const { calls, fetch } = recording(() => assert.fail("input was sent"));
  // 顶层的 undefined 是省略，不发出；嵌在值里面的 undefined 不是 JSON 值。
  for (const value of [Infinity, 1n, () => {}, [undefined]]) {
    await assert.rejects(postCommand({ objectId: "o", name: "go", values: { at: value } }, { fetch }), (error) =>
      error instanceof PublicValueError && error.executed === false);
  }
  assert.equal(calls.length, 0);
});

test("invokeCommand sends values by name and leaves binding to the server", async () => {
  const { calls, fetch } = recording(() => Response.json({ value: "set" }));
  assert.deepEqual(await invokeCommand("interlocking", "request_route", { train: "T1", route: "A-L1", via: undefined }, { fetch, caller: "页面" }), { value: "set" });
  assert.deepEqual(calls[0].body, {
    object_id: "interlocking", name: "request_route", values: { train: "T1", route: "A-L1" }, caller: "页面",
  });
});

test("errorEnvelope reads only JSON envelopes", async () => {
  assert.deepEqual(await errorEnvelope(Response.json({ detail: "x", error: envelope }, { status: 422 })), envelope);
  assert.equal(await errorEnvelope(new Response("<html/>", { status: 502, headers: { "content-type": "text/html" } })), null);
  assert.equal(await errorEnvelope(Response.json({ detail: "no error key" }, { status: 400 })), null);
});
