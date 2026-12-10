import { test as base, expect, type Page } from '@playwright/test'

/*
 * 检查器 e2e 共用的夹具：每条用例结束时页面上没有 console error、pageerror 与外部请求；openObject 从目录打开一个对象，
 * 等它的面板接上观察。用例按话题分文件（smoke.spec.ts、forms.spec.ts），共用这一份。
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

export async function openObject(page: Page, id: string) {
  await page
    .getByRole('navigation', { name: '对象', exact: true })
    .getByRole('button', { name: new RegExp(`^${id}\\b`) })
    .click()
  const panel = page.locator(`[data-panel="${id}"]`)
  await expect(panel).toHaveAttribute('data-status', 'live')
  return panel
}
