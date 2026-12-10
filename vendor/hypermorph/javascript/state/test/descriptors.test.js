import test from "node:test";
import assert from "node:assert/strict";
import { openDescriptorCache } from "../index.js";

const counter = { object_id: "counter-1", fields: [], commands: [] };

// 按次序回答请求；回答是函数时调用它（可以抛错或返回挂起的 Promise）。
function scripted(...answers) {
  const urls = [];
  const fetch = async (url) => {
    urls.push(url);
    const answer = answers.shift();
    return typeof answer === "function" ? answer() : answer;
  };
  return { urls, fetch };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const notFound = () => Response.json(
  { detail: "no object", error: { identifier: "hypermorph.ObjectNotFoundError", message: "no object" } }, { status: 404 },
);

test("holders of one identity share one request and one entry", async () => {
  const { urls, fetch } = scripted(Response.json(counter));
  const cache = openDescriptorCache({ fetch, baseUrl: "http://bench" });
  const first = cache.hold("counter-1");
  const second = cache.hold("counter-1");
  await settle();
  assert.deepEqual(urls, ["http://bench/object/descriptor?object_id=counter-1"]);
  const entry = cache.read("counter-1");
  assert.deepEqual(entry, { descriptor: counter, failure: null });
  assert.equal(cache.read("counter-1"), entry, "内容不变时是同一个对象");
  first.release();
  assert.equal(cache.read("counter-1"), entry, "还有持有者时不丢");
  second.release();
  // 最后一个持有者释放的那一拍过完才丢（同一拍里又持有就留着）。
  await settle();
  assert.deepEqual(cache.read("counter-1"), { descriptor: null, failure: null });
});

test("a verdict from the server is not remembered; only retry asks again", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { urls, fetch } = scripted(notFound, Response.json(counter));
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  await settle();
  assert.deepEqual(cache.read("counter-1"), {
    descriptor: null, failure: { status: 404, error: { identifier: "hypermorph.ObjectNotFoundError", message: "no object" } },
  });
  // 信封是服务端此刻的回答：不自己重试，等调用方在情况变了时 retry。
  t.mock.timers.tick(10_000);
  await settle();
  assert.equal(urls.length, 1);
  cache.retry("counter-1");
  await settle();
  assert.deepEqual(cache.read("counter-1"), { descriptor: counter, failure: null });
  cache.retry("counter-1");
  await settle();
  assert.equal(urls.length, 2, "已有描述时 retry 不再请求");
  held.release();
});

test("a passing fault is retried with backoff while held", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const gateway = () => new Response("<html>bad gateway</html>", { status: 502, headers: { "content-type": "text/html" } });
  const { urls, fetch } = scripted(() => { throw new TypeError("network"); }, gateway, Response.json(counter));
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  await settle();
  assert.deepEqual(cache.read("counter-1").failure, { status: 0, error: "TypeError: network" });
  cache.retry("counter-1");
  t.mock.timers.tick(49);
  await settle();
  assert.equal(urls.length, 1, "等退避期间 retry 与时间未到都不请求");
  t.mock.timers.tick(1);
  await settle();
  assert.equal(urls.length, 2);
  assert.deepEqual(cache.read("counter-1"), { descriptor: null, failure: { status: 502, error: "HTTP 502" } });
  t.mock.timers.tick(99);
  await settle();
  assert.equal(urls.length, 2, "第二次间隔翻倍");
  t.mock.timers.tick(1);
  await settle();
  assert.deepEqual(cache.read("counter-1"), { descriptor: counter, failure: null });
  held.release();
});

test("releasing the last holder cancels a waiting retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { urls, fetch } = scripted(() => { throw new TypeError("network"); });
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  await settle();
  held.release();
  await settle();
  t.mock.timers.tick(10_000);
  await settle();
  assert.equal(urls.length, 1);
  assert.deepEqual(cache.read("counter-1"), { descriptor: null, failure: null });
});

test("retry does nothing while a request is in flight or nobody holds the identity", async () => {
  let answer;
  const { urls, fetch } = scripted(() => new Promise((resolve) => { answer = resolve; }));
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  cache.retry("counter-1");
  cache.retry("nobody");
  assert.equal(urls.length, 1);
  answer(Response.json(counter));
  await settle();
  held.release();
  held.release();
  await settle();
  assert.equal(cache.read("counter-1").descriptor, null);
});

test("an identity held again after its last release asks again; a late answer for the old holders is dropped", async () => {
  // 同一身份关闭后以新对象再打开：新的持有不能读到旧对象的描述。关闭与再打开之间总要先经过最后一次释放、再过一拍。
  let late;
  const reopened = { ...counter, fields: [{ name: "value" }] };
  const { urls, fetch } = scripted(() => new Promise((resolve) => { late = resolve; }), Response.json(reopened));
  const cache = openDescriptorCache({ fetch });
  cache.hold("counter-1").release();
  await settle();
  cache.hold("counter-1");
  await settle();
  assert.equal(urls.length, 2);
  assert.deepEqual(cache.read("counter-1").descriptor, reopened);
  late(Response.json(counter));
  await settle();
  assert.deepEqual(cache.read("counter-1").descriptor, reopened);
});

test("released and held again in the same tick, an identity keeps its description and does not ask again", async () => {
  // 同一次 React 提交里先卸载旧件、再挂载新件（换屏、面板换代）：与观察的持有同一条规矩，这一拍里什么都没发生。
  const { urls, fetch } = scripted(Response.json(counter));
  const cache = openDescriptorCache({ fetch });
  let heard = 0;
  cache.subscribe(() => { heard += 1; });
  const first = cache.hold("counter-1");
  await settle();
  heard = 0;
  first.release();
  const second = cache.hold("counter-1");
  await settle();
  assert.equal(urls.length, 1);
  assert.deepEqual(cache.read("counter-1").descriptor, counter);
  assert.equal(heard, 0);
  second.release();
  await settle();
  assert.equal(cache.read("counter-1").descriptor, null);
});

test("listeners hear when a description arrives and when it is dropped", async () => {
  const { fetch } = scripted(Response.json(counter));
  const cache = openDescriptorCache({ fetch });
  let heard = 0;
  const stop = cache.subscribe(() => { heard += 1; });
  const held = cache.hold("counter-1");
  await settle();
  assert.equal(heard, 1);
  held.release();
  await settle();
  assert.equal(heard, 2);
  stop();
});


// 描述属于一生（Hypermorph 的“页面跨过一次重启”）：服务被硬杀以后同一份观察接上新 Runtime 里的新一生，持有没有释放。
const first = { runtime: "r1", order: 1 };
const after = { runtime: "r2", order: 1 };
const later = { runtime: "r3", order: 1 };
const lived = (life, fields = []) => ({ ...counter, life, fields });

test("a description of another life is not handed out, and retry with the entry's life asks again", async () => {
  const { urls, fetch } = scripted(Response.json(lived(first)), Response.json(lived(after, [{ name: "label" }])));
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  await settle();
  assert.deepEqual(cache.read("counter-1", first).descriptor, lived(first));
  cache.retry("counter-1", first);
  await settle();
  assert.equal(urls.length, 1, "同一生时 retry 不再请求");
  // 条目接上了新的一生：旧一生的描述不交出，重新取。
  assert.deepEqual(cache.read("counter-1", after), { descriptor: null, failure: null });
  cache.retry("counter-1", after);
  assert.equal(urls.length, 2);
  assert.deepEqual(cache.read("counter-1", after).descriptor, null, "在途时仍读不到旧一生的");
  await settle();
  assert.deepEqual(cache.read("counter-1", after).descriptor, lived(after, [{ name: "label" }]));
  held.release();
});

test("a description of a later life waits for the entry to catch up", async () => {
  // 取的时候服务又重启了一次：回来的是更晚的一生。条目还在 after 时读不到它，也不因此一再请求。
  const { urls, fetch } = scripted(Response.json(lived(first)), Response.json(lived(later)));
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  await settle();
  cache.retry("counter-1", after);
  await settle();
  assert.equal(urls.length, 2);
  assert.equal(cache.read("counter-1", after).descriptor, null);
  assert.deepEqual(cache.read("counter-1", later).descriptor, lived(later));
  held.release();
});

test("without a life to compare the description is handed out as before", async () => {
  const { urls, fetch } = scripted(Response.json(lived(first)));
  const cache = openDescriptorCache({ fetch });
  const held = cache.hold("counter-1");
  await settle();
  // 条目还没有基线（一生为 null）：无从比较。
  assert.deepEqual(cache.read("counter-1").descriptor, lived(first));
  assert.deepEqual(cache.read("counter-1", null).descriptor, lived(first));
  cache.retry("counter-1", null);
  await settle();
  assert.equal(urls.length, 1);
  held.release();
});
