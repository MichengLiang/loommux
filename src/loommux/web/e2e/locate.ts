/*
 * 页面上按号认一台 kernel：卡片、看板的勾选框与行、Agent 视角的选项。可访问名都是“号 描述”（卡片取自标题，勾选框写
 * “选中 号 描述”）。号是数字，页面上到处是数字，号与号之间又互为前缀（1、10、1/1）：按子串认，1 会认到 10 与 1/1，
 * 所以一律认“号后面紧跟空格或到头”。
 */
import type { Locator, Page } from '@playwright/test'

const named = (prefix: string, id: string) =>
  new RegExp(`^${prefix}${id.replaceAll('/', '\\/')}(?: |$)`)

/** 号为 id 的那张卡片。 */
export const cardOf = (page: Page, id: string) => page.getByRole('article', { name: named('', id) })

/** scope 里号为 id 的那一行的勾选框。 */
export const checkboxOf = (scope: Locator, id: string) =>
  scope.getByRole('checkbox', { name: named('选中 ', id) })

/** 看板上号为 id 的那一行：行里到处是数字（内存、时间、进程号），按号认行要认它的勾选框。 */
export const rowOf = (scope: Locator, id: string) =>
  scope.getByRole('row').filter({
    has: scope.page().getByRole('checkbox', { name: named('选中 ', id) }),
  })

/** Agent 视角选择器里号为 id 的那一项（下拉要先打开）。 */
export const optionOf = (page: Page, id: string) =>
  page.getByRole('option', { name: named('', id) })
