import { test as base, expect, type ConsoleMessage, type Page } from '@playwright/test'

/**
 * 每条浏览器测试都守着的两件事（showhouse 的 02 号书 :ref:`每条浏览器测试都守着的两件事`）。两只夹具都是 auto 的，用例不用
 * 提它们就生效；用例要看收到了什么、或清掉预料之中的几条，取夹具的那个数组。
 *
 * 这个文件属于壳，不认识哪一个应用：应用在自己的 e2e/test.ts 里接着它加假后端这类自己的夹具，spec 从那里导入 test。
 */
export const test = base.extend<{
  browserErrors: string[]
  outsideRequests: string[]
  writtenByBrowser: (message: ConsoleMessage) => boolean
}>({
  /**
   * 这一行 console.error 是不是浏览器替接口写的：接口回答 4xx、5xx 时浏览器自己写一行，页面已经接住了，不是程序错误。
   * 哪些地址是自己的接口只有应用知道，由应用覆盖这只夹具；不覆盖时一行也不放过。
   */
  // Playwright 从第一个参数的解构认出夹具依赖谁：不依赖别的夹具，就写空的解构（它的文档也这样写）。
  // oxlint-disable-next-line no-empty-pattern
  writtenByBrowser: async ({}, provide) => provide(() => false),

  /** 程序错误：console.error 与没人接住的错误。预料之中、页面已经画出来的失败写 console.warn，不在里面。 */
  browserErrors: [
    async ({ context, writtenByBrowser }, provide) => {
      const errors: string[] = []
      const watch = (page: Page) => {
        page.on('pageerror', (error) => errors.push(error.message))
        page.on('console', (message) => {
          if (message.type() === 'error' && !writtenByBrowser(message)) errors.push(message.text())
        })
      }
      // 按住 Ctrl 点开的新标签页也是这条用例的页面：盯着整个 context，不只盯第一页。
      context.pages().forEach(watch)
      context.on('page', watch)
      await provide(errors)
      context.off('page', watch)
      expect(errors, '页面上出现了程序错误（console.error 或没人接住的错误）').toEqual([])
    },
    { auto: true },
  ],

  /** 发往自己的服务以外的请求：截下不放行，用例结束时有一条就红。 */
  outsideRequests: [
    async ({ context, baseURL }, provide) => {
      // 没有 baseURL 就分不出哪个是自己的服务：悄悄不查，等于这一条从来没守过。
      if (!baseURL)
        throw new Error(
          'e2e/browser-test.ts 要 baseURL 才认得出自己的服务：在 playwright.config.ts 的 use 里给它',
        )
      const own = new URL(baseURL).origin
      const outside: string[] = []
      // 只接别处的：自己服务的请求不经过这里，应用的假后端照常接。about:、data:、blob: 不出本机，不算。
      await context.route(
        (url) => /^https?:$/.test(url.protocol) && url.origin !== own,
        (route) => {
          outside.push(`${route.request().method()} ${route.request().url()}`)
          return route.abort()
        },
      )
      await provide(outside)
      expect(outside, '页面向自己的服务以外发了请求').toEqual([])
    },
    { auto: true },
  ],
})

export { expect }
