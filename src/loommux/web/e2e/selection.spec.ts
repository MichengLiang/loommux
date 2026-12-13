/// <reference lib="dom" />
/*
 * Kernel 列表里勾几台、一起回收（docs/explanation/pages.rst 的“Kernel 列表”）。选中条与勾怎样画、怎样点，showhouse 有
 * 它们自己的测试；这里看的是勾着的是哪几台、收的又是哪几台。
 */
import type { Page } from '@playwright/test'

import { kernel, state } from './api.ts'
import { expect, test } from './fixtures.ts'
import { rowOf } from './locate.ts'

const tick = (page: Page, id: string) =>
  page.getByRole('checkbox', { name: `选中 ${id}`, exact: true })
const all = (page: Page) => page.getByRole('checkbox', { name: '全选' })
const bar = (page: Page) => page.getByRole('group', { name: /^已选/ })
const ask = (page: Page) => bar(page).getByRole('button', { name: '回收…' }).click()
const confirmOf = (page: Page) => {
  const dialog = page.getByRole('alertdialog')
  return { dialog, recycle: dialog.getByRole('button', { name: '回收' }) }
}

test('勾几台一起回收：孩子随父 kernel，没勾的还在；收完选中条没有了', async ({ page, request }) => {
  const team = await kernel(request, '主刀')
  const helper = await kernel(request, '跑测试', team)
  const other = await kernel(request, '另一台')
  const kept = await kernel(request, '留着')
  await page.goto('/#/kernels')
  // 先勾了孩子再勾父 kernel：孩子改为随它走，不单独收一遍。
  await tick(page, helper).click()
  await expect(bar(page)).toContainText('已选 1 台')
  await tick(page, team).click()
  await expect(tick(page, helper)).toBeChecked()
  await expect(tick(page, helper)).toBeDisabled()
  await expect(bar(page)).toContainText('已选 2 台')
  await tick(page, other).click()
  await expect(bar(page)).toContainText('已选 3 台')
  await expect(all(page)).toHaveAttribute('aria-checked', 'mixed')
  await expect(page).toHaveURL(/#\/kernels$/)

  await ask(page)
  const { dialog, recycle } = confirmOf(page)
  await expect(dialog).toHaveAccessibleName('回收 3 台 Kernel？')
  await expect(dialog.getByRole('listitem')).toHaveText([
    new RegExp(`^${team} 主刀.*连同 ${helper}`),
    new RegExp(`^${other} 另一台`),
  ])
  await recycle.click()
  await expect(dialog).toHaveCount(0, { timeout: 20_000 })
  for (const id of [team, helper, other])
    await expect(rowOf(page, id)).toHaveCount(0, { timeout: 20_000 })
  await expect(rowOf(page, kept)).toBeVisible()
  await expect(bar(page)).toHaveCount(0)
  await expect(all(page)).toBeFocused()
})

test('看到名单以后有人用过的不收，说出来；再按一次才收', async ({ page, request }) => {
  const used = await kernel(request, '又有人用')
  const idle = await kernel(request, '闲着')
  await page.goto('/#/kernels')
  await all(page).click()
  await ask(page)
  const { dialog, recycle } = confirmOf(page)
  await expect(dialog.getByRole('listitem')).toHaveCount(2)
  const look = await request.post(`/objects/${used}/commands/look`, { data: { source: '1' } })
  expect(look.ok()).toBe(true)
  await recycle.click()
  await expect(dialog.getByRole('alert')).toHaveText('1 台没有收。', { timeout: 20_000 })
  await expect(dialog.getByRole('listitem')).toHaveText([/又有人用.*在你看到以后又被操作过/])
  await expect(rowOf(page, idle)).toHaveCount(0)
  expect((await state(request, used)).status).toBe('idle')

  await recycle.click()
  await expect(dialog).toHaveCount(0, { timeout: 20_000 })
  await expect(rowOf(page, used)).toHaveCount(0, { timeout: 20_000 })
})

test('换了搜索词，先前勾的仍算在内；全选只勾眼前的；取消就都不算了', async ({ page, request }) => {
  const first = await kernel(request, '甲')
  const second = await kernel(request, '乙')
  const third = await kernel(request, '丙')
  await page.goto('/#/kernels')
  const search = page.getByRole('searchbox')
  await search.fill('甲')
  await expect(rowOf(page, second)).toHaveCount(0)
  await all(page).click()
  await search.fill('乙')
  await expect(rowOf(page, second)).toBeVisible()
  await tick(page, second).click()
  await expect(bar(page)).toContainText('已选 2 台')
  await search.fill('')
  await expect(tick(page, first)).toBeChecked()
  await expect(tick(page, third)).not.toBeChecked()
  await bar(page).getByRole('button', { name: '取消选择' }).click()
  await expect(bar(page)).toHaveCount(0)
  await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(0)
})

test('守护进程重启以后，同一个号是另一台：原来勾着的不算', async ({ page, request, daemon }) => {
  const id = await kernel(request, '原来的')
  await page.goto('/#/kernels')
  await tick(page, id).click()
  await expect(bar(page)).toContainText('已选 1 台')
  await daemon.restart()
  expect(await kernel(request, '新来的')).toBe(id)
  await expect(rowOf(page, id)).toContainText('新来的', { timeout: 20_000 })
  await expect(tick(page, id)).not.toBeChecked()
  await expect(bar(page)).toHaveCount(0)
})

test('名单开着时守护进程重启：名单里的那台不在了，不换成同号的另一台', async ({
  page,
  request,
  daemon,
}) => {
  const id = await kernel(request, '原来的')
  await page.goto('/#/kernels')
  await tick(page, id).click()
  await ask(page)
  const { dialog } = confirmOf(page)
  await expect(dialog.getByRole('listitem')).toHaveText(/原来的/)
  await daemon.restart()
  expect(await kernel(request, '新来的')).toBe(id)
  await expect(page.getByRole('row').filter({ hasText: '新来的' })).toHaveCount(1, {
    timeout: 20_000,
  })
  await expect(dialog).toHaveCount(0)
  expect((await state(request, id)).status).toBe('idle')
})

test('手机宽度：勾得着，名单放得下，横向不溢出', async ({ page, request }) => {
  const id = await kernel(
    request,
    '一句写得很长很长的描述，说清楚这一台此后在做什么，长到一行放不下',
  )
  await page.setViewportSize({ width: 375, height: 667 })
  await page.goto('/#/kernels')
  await tick(page, id).click()
  await expect(bar(page)).toBeInViewport({ ratio: 1 })
  await ask(page)
  const { dialog } = confirmOf(page)
  await expect(dialog).toBeInViewport({ ratio: 1 })
  for (const box of [dialog, dialog.getByRole('list'), page.locator('main')])
    expect(await box.evaluate((node) => node.scrollWidth - node.clientWidth)).toBe(0)
})
