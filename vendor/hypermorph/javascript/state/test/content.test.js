import test from "node:test";
import assert from "node:assert/strict";
import { CommandResultUnknownError, RemoteCommandError, contentUrl, uploadContent } from "../index.js";

const content = { sha256: "a".repeat(64), size: 3, media_type: "image/png" };

/** 一个照脚本回答的 XMLHttpRequest：记下请求，send 时先报一次进度，再交出 respond 给的回答。 */
function scripted(respond) {
  const sent = [];
  class Fake {
    constructor() { this.headers = {}; this.upload = {}; }
    open(method, url) { this.method = method; this.url = url; }
    setRequestHeader(name, value) { this.headers[name] = value; }
    abort() { this.onabort?.(); }
    send(body) {
      sent.push(this);
      this.body = body;
      this.upload.onprogress?.({ loaded: 1, total: 3 });
      const answer = respond(this);
      if (answer === "network") { this.onerror(); return; }
      if (answer === "hold") return;
      [this.status, this.responseText] = answer;
      this.onload();
    }
  }
  return { Fake, sent };
}

test("contentUrl writes the type from the value", () => {
  assert.equal(contentUrl(content), `/content/${"a".repeat(64)}?type=image%2Fpng`);
  assert.equal(contentUrl({ ...content, media_type: "audio/wav" }, { baseUrl: "http://box" }), `http://box/content/${"a".repeat(64)}?type=audio%2Fwav`);
});

test("a file goes to POST /content with its type and comes back as Content, with progress", async () => {
  const { Fake, sent } = scripted(() => [200, JSON.stringify(content)]);
  const progress = [];
  const file = new Blob(["png"], { type: "image/png" });
  assert.deepEqual(await uploadContent(file, { baseUrl: "http://box", XMLHttpRequest: Fake, onProgress: (step) => progress.push(step) }), content);
  assert.equal(sent[0].method, "POST");
  assert.equal(sent[0].url, "http://box/content");
  assert.equal(sent[0].headers["content-type"], "image/png");
  assert.equal(sent[0].body, file);
  assert.deepEqual(progress, [{ loaded: 1, total: 3 }]);
});

test("a file the browser cannot type goes up as octet-stream", async () => {
  const { Fake, sent } = scripted(() => [200, JSON.stringify({ ...content, media_type: "application/octet-stream" })]);
  await uploadContent(new Blob(["?"]), { XMLHttpRequest: Fake });
  assert.equal(sent[0].headers["content-type"], "application/octet-stream");
});

test("a refusal reads the error envelope; a lost answer is unknown", async () => {
  const envelope = { identifier: "hypermorph.content.errors.MediaTypeError", message: "'png' is not a media type", arguments: ["png"], data: {}, phase: "admission", executed: false, committed: false };
  const refused = scripted(() => [400, JSON.stringify({ detail: envelope.message, error: envelope })]);
  await assert.rejects(uploadContent(new Blob(["x"]), { XMLHttpRequest: refused.Fake }), (error) =>
    error instanceof RemoteCommandError && error.identifier === envelope.identifier && error.diagnostics.status === 400);

  const lost = scripted(() => "network");
  await assert.rejects(uploadContent(new Blob(["x"]), { XMLHttpRequest: lost.Fake }), CommandResultUnknownError);
  const gateway = scripted(() => [502, "<html>bad gateway</html>"]);
  await assert.rejects(uploadContent(new Blob(["x"]), { XMLHttpRequest: gateway.Fake }), (error) =>
    error instanceof CommandResultUnknownError && /HTTP 502/.test(error.message));
});

test("an abort is the caller's decision and stays an abort", async () => {
  const { Fake } = scripted(() => "hold");
  const controller = new AbortController();
  const pending = uploadContent(new Blob(["x"]), { XMLHttpRequest: Fake, signal: controller.signal });
  controller.abort();
  await assert.rejects(pending, (error) => error.name === "AbortError");
  await assert.rejects(uploadContent(new Blob(["x"]), { XMLHttpRequest: Fake, signal: controller.signal }), (error) => error.name === "AbortError");
});
