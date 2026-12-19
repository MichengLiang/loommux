/**
 * 浏览器测试的接线：页面由应用自己的预览服务器给出，协议的那几条路径经 Playwright 改投到这条用例的世界
 * （docs/explanation/fake-backend.rst 的“形状”）。页面看到的仍是自己的地址，流照常开着；应用自己的路由夹具与壳的
 * “没有向外发请求”的夹具照常工作，因为 Playwright 照原来的地址匹配路由。
 *
 * 按结构写，不导入 Playwright：context 只要有 route(匹配, 处理)；拷走这个包的应用不必让它跟着自己的 Playwright 版本走。
 */
import paths from "../protocol.paths.json" with { type: "json" };

// 协议回答的路径的第一段（/object、/objects、/commands……），由 create_app 的路由导出：多的、少的都由门禁核对。
const FIRST_SEGMENTS = new Set(paths);

/** 这个地址是不是协议的路径：第一段在 protocol.paths.json 里。 */
export function isProtocolUrl(url) {
  const { pathname } = typeof url === "string" ? new URL(url) : url;
  return FIRST_SEGMENTS.has(`/${pathname.split("/")[1]}`);
}

/** 把页面发往协议路径的请求改投到 origin（serve(world) 交回的那一个），路径与查询原样。 */
export async function routeProtocol(context, origin) {
  await context.route(isProtocolUrl, (route) => {
    const url = new URL(route.request().url());
    return route.continue({ url: `${origin}${url.pathname}${url.search}` });
  });
}
