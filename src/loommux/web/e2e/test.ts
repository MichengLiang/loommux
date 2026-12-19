/*
 * 对着世界的那一层（docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）：spec 都从这里导入 test。每条用例都守着的
 * 两件事（页面上没有程序错误、没有向自己的服务以外发请求）来自壳的 e2e/browser-test.ts（拷自 showhouse），这里接着它加这一层的夹具：
 *
 * - world：Hypermorph 的假后端，每条用例一个。页面由 vp preview 给出构建产物（playwright.config.ts 的 webServer），发往对象协议的请求经
 *   Playwright 改投到这一个世界；页面看到的仍是自己的地址。
 * - keeper：在世界里扮守护者，开出 daemon、board、presence，用例经它开 kernel、交格子（e2e/keeper.ts）。它还回答守护者自己的路由
 *   （交回那一页），世界不认识那条路由。
 *
 * 世界与 keeper 都没回答好的请求，用例结束时让它红：放过去的话，页面照样画出一个“出错了”，正在测出错样子的用例就悄悄绿了。
 * 用例自己拦请求时写 route.fallback()，不写 route.continue()：continue 直接发到网络，绕过后面改投到世界的那一层。
 */
import type { ConsoleMessage } from '@playwright/test'

import { openWorld, type World } from '../hypermorph/world/index.js'
import { isProtocolUrl, routeProtocol } from '../hypermorph/world/route.js'
import { serve } from '../hypermorph/world/serve.js'

import { test as base, expect } from './browser-test.ts'
import { Keeper } from './keeper.ts'

export { expect }

/** 守护者自己的路由：交回那一页（docs/explanation/doors.rst 的“Agent 那扇门与自己的页面”）。 */
const isKeeperRoute = (url: URL) => /^\/kernels\/[^/]+\/cells\/\d+\/page$/.test(url.pathname)

/**
 * 接口回答 4xx、用例掐断请求、世界不在的时候，浏览器自己往控制台写一行“Failed to load resource”，来源是接口的地址；页面已经接住
 * 并画了出来，不是程序错误。
 */
const isInterfaceFailure = (message: ConsoleMessage) => {
  const { url } = message.location()
  return URL.canParse(url) && (isProtocolUrl(url) || isKeeperRoute(new URL(url)))
}

export const test = base.extend<{ world: World; keeper: Keeper }>({
  // oxlint-disable-next-line no-empty-pattern
  writtenByBrowser: async ({}, provide) => provide(isInterfaceFailure),
  world: [
    async ({ context }, provide) => {
      const world = openWorld({ runtime: 'loommux' })
      const face = await serve(world)
      await routeProtocol(context, face.origin)
      await provide(world)
      await face.close()
      expect(
        world.unanswered,
        '世界没有回答这些请求：在用例里开对象，或登记这条命令怎样回答',
      ).toEqual([])
    },
    { auto: true },
  ],
  keeper: [
    async ({ world, context }, provide) => {
      const keeper = new Keeper(world)
      await context.route(isKeeperRoute, (route) =>
        route.fulfill({
          contentType: 'application/json',
          ...keeper.answerPage(new URL(route.request().url())),
        }),
      )
      await provide(keeper)
      expect(
        keeper.unanswered,
        '守护者自己的路由上没有回答这些请求：用 kernel.page(…) 给出那一页',
      ).toEqual([])
    },
    { auto: true },
  ],
})

/**
 * 一扇由用例打开的闸：拦住的请求 ``await opened``，用例采够了、看够了再 ``release()``。不按时长放：机器慢时，按住 300ms
 * 可能在页面走到要测的那一段之前就放开了（docs/explanation/testing.rst 的“判据只取决于被测的树”）。
 */
export function hold() {
  let release = () => {}
  const opened = new Promise<void>((done) => {
    release = done
  })
  return { opened, release: () => release() }
}
