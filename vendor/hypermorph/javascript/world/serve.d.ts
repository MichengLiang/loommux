import type { World } from "./index.js";

export interface WorldServer {
  /** 形如 http://[::1]:43521；浏览器测试把协议路径改投到这里。 */
  readonly origin: string;
  /** 拆掉全部连接，关服务器。 */
  close(): Promise<void>;
}
/** 世界的 HTTP 脸：每条用例一台。 */
export declare function serve(world: World, options?: { host?: string; port?: number }): Promise<WorldServer>;
