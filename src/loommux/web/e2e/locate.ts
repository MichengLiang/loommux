/*
 * 页面上按号认一台 kernel：列表的行、清理闲置的勾、Agent 视角的选项，可访问名都是“号 描述”。号是数字，页面上到处是数字，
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

/** Agent 视角选择器里号为 id 的那一项（下拉要先打开）。 */
export const optionOf = (page: Page, id: string) => page.getByRole('option', { name: named(id) })
