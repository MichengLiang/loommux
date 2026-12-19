/*
 * 页面上按号认一台 kernel：列表的行、清理闲置的勾，可访问名都是“号 描述”。号是数字，页面上到处是数字，
 * 号与号之间又互为前缀（1、10、1/1）：按子串认，1 会认到 10 与 1/1，所以一律认“号后面紧跟空格或到头”。
 */
import type { Page } from '@playwright/test'

const named = (id: string) => new RegExp(`^${id.replaceAll('/', '\\/')}(?: |$)`)

/** 列表上号为 id 的那一行。 */
export const rowOf = (page: Page, id: string) =>
  page.getByRole('row').filter({ has: page.getByRole('link', { name: named(id) }) })

/** 清理闲置的名单里号为 id 的那一项，与它的勾。 */
export const lineOf = (page: Page, id: string) =>
  page
    .getByRole('dialog')
    .getByRole('listitem')
    .filter({ has: page.getByRole('checkbox', { name: named(id) }) })

/** 列表上勾一台、全选、选中条、按“回收…”、确认回收的对话框。 */
export const tick = (page: Page, id: string) =>
  page.getByRole('checkbox', { name: `选中 ${id}`, exact: true })
export const all = (page: Page) => page.getByRole('checkbox', { name: '全选' })
export const bar = (page: Page) => page.getByRole('group', { name: /^已选/ })
export const ask = (page: Page) => bar(page).getByRole('button', { name: '回收…' }).click()
export const confirmOf = (page: Page) => {
  const dialog = page.getByRole('alertdialog')
  return { dialog, recycle: dialog.getByRole('button', { name: '回收' }) }
}

/** 打开清理闲置，交回对话框与里面的几样。 */
export const openTidy = async (page: Page) => {
  await page.goto('/#/kernels')
  await page.getByRole('button', { name: '清理闲置' }).click()
  const dialog = page.getByRole('dialog', { name: '清理闲置' })
  return {
    dialog,
    idle: dialog.getByRole('textbox', { name: '最后操作超过' }),
    away: dialog.getByRole('textbox', { name: '会话断开超过' }),
    recycle: dialog.getByRole('button', { name: /^回收/ }),
  }
}
