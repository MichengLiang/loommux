/**
 * 进程内的 EventSource，读世界的 fetch 交回的事件流；不开浏览器的逻辑测试把它与 world.fetch 交给 openObjectWatch。
 * 用例经 world.EventSource 取它，不直接导入这个文件。
 *
 * 只学 @hypermorph/state 用到的那几样原生行为：连上是 OPEN；网络错误或流没有结束事件就断了，是 CONNECTING、onerror、
 * 过一会儿自己重连；回答不是 200 的事件流，是 CLOSED、onerror、不再重连（HTML 标准的 “fail the connection”）。
 */
export function eventSourceOf(world, { reconnect = 10 } = {}) {
  return class WorldEventSource {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSED = 2;
    #listeners = new Map();
    #reader = null;
    constructor(url) {
      this.url = url;
      this.readyState = WorldEventSource.CONNECTING;
      this.onerror = null;
      // 原生的也是构造以后才连：监听器在构造之后挂上。
      queueMicrotask(() => this.#connect());
    }
    addEventListener(type, listener) {
      this.#listeners.set(type, [...(this.#listeners.get(type) ?? []), listener]);
    }
    close() {
      this.readyState = WorldEventSource.CLOSED;
      this.#reader?.cancel().catch(() => {});
      this.#reader = null;
    }
    #lost() {
      if (this.readyState === WorldEventSource.CLOSED) return;
      this.readyState = WorldEventSource.CONNECTING;
      this.#reader = null;
      this.onerror?.({ type: "error" });
      if (this.readyState !== WorldEventSource.CLOSED) setTimeout(() => this.#connect(), reconnect);
    }
    async #connect() {
      if (this.readyState === WorldEventSource.CLOSED) return;
      let response;
      try {
        response = await world.fetch(this.url, { headers: { accept: "text/event-stream" } });
      } catch {
        return this.#lost();
      }
      if (response.status !== 200 || !(response.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
        this.readyState = WorldEventSource.CLOSED;
        this.onerror?.({ type: "error" });
        return;
      }
      if (this.readyState === WorldEventSource.CLOSED) return void response.body.cancel();
      this.readyState = WorldEventSource.OPEN;
      this.#reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffered = "";
      try {
        for (;;) {
          const { done, value } = await this.#reader.read();
          if (done) break;
          buffered += value;
          let end;
          while ((end = buffered.indexOf("\n\n")) >= 0) {
            const block = buffered.slice(0, end);
            buffered = buffered.slice(end + 2);
            let type = "message";
            const data = [];
            for (const line of block.split("\n")) {
              if (line.startsWith("event: ")) type = line.slice(7);
              else if (line.startsWith("data: ")) data.push(line.slice(6));
            }
            if (this.readyState === WorldEventSource.CLOSED) return;
            for (const listener of this.#listeners.get(type) ?? []) listener({ type, data: data.join("\n") });
          }
        }
      } catch {
        // 读到一半断了：与流没有终止事件就结束同一种处置。
      }
      this.#lost();
    }
  };
}
