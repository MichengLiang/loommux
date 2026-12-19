/// <reference lib="dom" />
/*
 * Kernel 列表上要守护者真的那样做才证明得了的几条：收不收、连同谁一起收、号重发以后同一个号是另一台
 * （docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）。每条测试有自己的守护进程（e2e-daemon/test.ts）。
 */
import type { Page } from '@playwright/test'

import { ask, bar, confirmOf, lineOf, openTidy, rowOf, tick, all } from '../e2e/locate.ts'

import { kernel, state } from './api.ts'
import { expect, test } from './test.ts'

/**
 * 记下页面问了看板什么，再去掉时间转给守护者：条件最少写 1 分钟，而测试里的 kernel 都是刚建的。哪些合条件由守护者判，
 * 有它自己的测试；这里看的是拿到名单以后，收的是哪几台。
 */
async function askWithoutTime(page: Page) {
  const asked: { group: string; condition: Record<string, unknown> }[] = []
  await page.route('**/commands', async (route) => {
    const body = route.request().postDataJSON() as { name: string; values: (typeof asked)[number] }
    if (body.name !== 'select') return route.continue()
    asked.push(body.values)
    const condition = { ...body.values.condition, idle_minutes: null, away_minutes: null }
    return route.continue({
      postData: JSON.stringify({ ...body, values: { ...body.values, condition } }),
    })
  })
  return asked
}

test('清理闲置：勾着的才收，孩子随父 kernel；看到以后有人用过的不收，说出来', async ({
  page,
  request,
}) => {
  const team = await kernel(request, '主刀')
  const helper = await kernel(request, '跑测试', team)
  const used = await kernel(request, '又有人用')
  const kept = await kernel(request, '留着')
  await askWithoutTime(page)
  const { dialog, recycle } = await openTidy(page)
  await expect(recycle).toHaveText('回收 4 台')
  await expect(lineOf(page, team)).toContainText(`连同 ${helper}`)
  await expect(lineOf(page, helper)).toContainText(`随 ${team} 一起回收`)
  await expect(lineOf(page, helper).getByRole('checkbox')).toBeDisabled()
  // 不收父 kernel 时，孩子可以单独收。
  await lineOf(page, team).getByRole('checkbox').click()
  await expect(recycle).toHaveText('回收 3 台')
  await expect(lineOf(page, helper).getByRole('checkbox')).toBeEnabled()
  await lineOf(page, team).getByRole('checkbox').click()
  await lineOf(page, kept).getByRole('checkbox').click()
  await expect(recycle).toHaveText('回收 3 台')

  expect(
    (await request.post(`/objects/${used}/commands/look`, { data: { source: '1' } })).ok(),
  ).toBe(true)
  await recycle.click()
  await expect(dialog.getByRole('status')).toHaveText('回收了 2 台，1 台没有收', {
    timeout: 20_000,
  })
  await expect(lineOf(page, helper)).toContainText('已回收')
  await expect(lineOf(page, used)).toContainText('在你看到以后又被操作过')
  await dialog.getByRole('button', { name: '关闭' }).click()
  await expect(rowOf(page, team)).toHaveCount(0)
  await expect(rowOf(page, helper)).toHaveCount(0)
  await expect(rowOf(page, used)).toBeVisible()
  await expect(rowOf(page, kept)).toBeVisible()
})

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
