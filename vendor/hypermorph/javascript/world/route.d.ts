/** Playwright 的 BrowserContext 里这里用到的那一点：按地址拦请求，交给处理函数。 */
interface RoutingContext {
  route(
    match: (url: URL) => boolean,
    handler: (route: { request(): { url(): string }; continue(options: { url: string }): Promise<unknown> }) => unknown,
  ): Promise<unknown>;
}
/** 这个地址是不是协议的路径：第一段在 protocol.paths.json 里。 */
export declare function isProtocolUrl(url: string | URL): boolean;
/** 把页面发往协议路径的请求改投到 origin（serve(world) 交回的那一个），路径与查询原样。 */
export declare function routeProtocol(context: RoutingContext, origin: string): Promise<void>;
