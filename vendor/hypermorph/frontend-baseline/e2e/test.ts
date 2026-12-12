import { test as base, expect } from '@playwright/test'

/*
 * 各 web 的浏览器测试都从这里导入 test：每条用例结束时，页面上没有 console error、pageerror 与外部请求。用例不用提它就
 * 生效；直接从 @playwright/test 导入 test 会绕开它，由 .oxlintrc.json 拦着。来源是 src/hypermorph/frontend-baseline。
 */
export const test = base.extend({
  page: async ({ page, baseURL }, runTest) => {
    const errors: string[] = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(error.message))
    // 页面只能访问自己的真实服务；测试不能悄悄依赖 CDN 或其他联网资源。
    await page.route('**/*', async (route) => {
      if (new URL(route.request().url()).origin === baseURL) await route.continue()
      else {
        errors.push(`外部请求：${route.request().url()}`)
        await route.abort()
      }
    })
    await runTest(page)
    expect(errors, 'console error / pageerror / 外部请求').toEqual([])
  },
})

export { expect }
