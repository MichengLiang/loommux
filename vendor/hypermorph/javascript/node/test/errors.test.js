import test from "node:test";
import assert from "node:assert/strict";
import {
  NodeClient, ObjectHandle, RemoteCommandError, CommandResultUnknownError, PublicValueError,
} from "../index.js";

const descriptor = {
  object_id: "desk", commands: [{ name: "enqueue", parameters: [{ name: "label", kind: "positional_or_keyword" }] }],
};

test("remote errors preserve identity, data and committed facts", async () => {
  const envelope = {
    identifier: "example.InvalidLabelError", message: "empty",
    arguments: ["empty"], data: { label: "" }, phase: "execution",
    executed: true, committed: false,
  };
  const client = new NodeClient("http://test", {
    fetchImpl: async () => Response.json({ error: envelope }, { status: 422 }),
  });
  await assert.rejects(
    new ObjectHandle(client, descriptor).invoke("enqueue", { label: "" }),
    (error) => error instanceof RemoteCommandError
      && error.identifier === envelope.identifier && error.committed === false
      && error.diagnostics.status === 422 && error.data.label === "",
  );
  client.close();
});

test("lost responses are unknown and commands are not retried", async () => {
  let calls = 0;
  const client = new NodeClient("http://test", {
    fetchImpl: async () => { calls += 1; throw new Error("response lost"); },
  });
  await assert.rejects(
    new ObjectHandle(client, descriptor).invoke("enqueue", { label: "项目" }),
    (error) => error instanceof CommandResultUnknownError && error.committed === null,
  );
  assert.equal(calls, 1);
  client.close();
});

test("non-JSON arguments fail before network delivery", async () => {
  const client = new NodeClient("http://test", {
    fetchImpl: async () => assert.fail("input was sent"),
  });
  // 按参数名给值时 undefined 表示省略，交给方法默认值，不是编码失败。
  for (const value of [Infinity, 1n, () => {}]) {
    await assert.rejects(
      new ObjectHandle(client, descriptor).invoke("enqueue", { label: value }),
      (error) => error instanceof PublicValueError && error.executed === false,
    );
  }
  client.close();
});
