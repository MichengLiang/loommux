/**
 * 世界的 HTTP 脸：把 world.fetch 接到一台真的 HTTP 服务器上，给浏览器里原生的 EventSource 与 fetch 用，每条用例一台。
 * Playwright 的 route.fulfill 只收完整的正文，不结束的观察流要从一条真的、开着的连接来。
 *
 * 只用 node:http；缺省绑 ::1 的 0 号端口（WSL 上没人听的 IPv4 本机端口不回 RST，连错了要白等两分钟）。服务不在时
 * （end、kill 以后）照连不上处置：拆掉连接。
 */
import { createServer } from "node:http";
import { once } from "node:events";

export async function serve(world, { host = "::1", port = 0 } = {}) {
  const sockets = new Set();
  const server = createServer(async (incoming, outgoing) => {
    const chunks = [];
    for await (const chunk of incoming) chunks.push(chunk);
    const body = chunks.length === 0 || incoming.method === "GET" ? undefined : Buffer.concat(chunks);
    let response;
    try {
      response = await world.fetch(incoming.url, { method: incoming.method, headers: incoming.headers, body });
    } catch (error) {
      // world.fetch 只在服务不在时拒绝（TypeError，照连不上处置）。别的拒绝是世界自己的缺陷：回 500 并说出来，不让它成为
      // 没人接住的 rejection，那会让起这台服务器的进程（多半是 Playwright 的 worker）整个退出。
      if (!world.up) {
        incoming.socket.destroy();
        return;
      }
      world.unanswered.push(`${incoming.method} ${incoming.url} failed in the world: ${error}`);
      outgoing.writeHead(500, { "content-type": "text/plain" }).end(String(error));
      return;
    }
    outgoing.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body === null) return outgoing.end();
    outgoing.flushHeaders();
    const reader = response.body.getReader();
    outgoing.on("close", () => reader.cancel().catch(() => {}));
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        outgoing.write(value);
      }
      outgoing.end();
    } catch {
      // 流被切断：没有终止事件就断，浏览器把它当网络错误，自己重连。
      outgoing.destroy();
    }
  });
  server.on("connection", (socket) => {
    sockets.add(socket);
    socket.on("close", () => sockets.delete(socket));
  });
  server.listen(port, host);
  await once(server, "listening");
  const address = server.address();
  return {
    origin: `http://[${address.address}]:${address.port}`,
    async close() {
      for (const socket of sockets) socket.destroy();
      server.close();
      await once(server, "close");
    },
  };
}
