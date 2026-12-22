import type { Page } from '@playwright/test'
import { expect, test } from '../e2e/browser-test.ts'

/*
 * 检查器 e2e 共用的一份：openObject 从目录打开一个对象，等它的面板接上观察。用例按话题分文件（smoke.spec.ts、
 * forms.spec.ts），都从这里导入；test 来自各 web 共用的 test.ts，它核对页面上没有报错与外部请求。
 */
export { expect, test }

export async function openObject(page: Page, id: string) {
  await page
    .getByRole('navigation', { name: '对象', exact: true })
    .getByRole('button', { name: new RegExp(`^${id}\\b`) })
    .click()
  const panel = page.locator(`[data-panel="${id}"]`)
  await expect(panel).toHaveAttribute('data-status', 'live')
  return panel
}
