/**
 * 暂时故障的重试间隔（毫秒）：第一次很快，之后翻倍，到上限为止。
 *
 * 观察的声明（watch.js）与对象的描述（descriptors.js）没有收到服务端裁决时都按它重试。与
 * Python 一侧跟随远端对象的重连退避（hypermorph.clients.views.DEFAULT_RETRY）相同，
 * 同一个服务端出错时，各种客户端回来敲门的节奏一致。服务端以错误信封给出的裁决不在此列：
 * 那是它对这一次请求的回答，原样重试只会得到同一个回答。
 */
export const RETRY_FIRST = 50;
export const RETRY_LONGEST = 2000;

/** 这一次之后的下一次间隔。 */
export function nextRetryDelay(delay) {
  return Math.min(delay * 2, RETRY_LONGEST);
}
