/*
 * Kernel 详情页取数不顺的时候：还在路上、没有取成、守护进程太旧。每条测试有自己的守护进程（e2e/fixtures.ts）。
 */
import { hold, kernel, submit } from './api.ts'
import { expect, test } from './fixtures.ts'
import { addressOf, on } from './kernel-page.ts'

test('要换上的一格还在路上时，画面仍是原来那一格；到了整块换掉', async ({ page, request }) => {
  const id = await kernel(request, '路上')
  await submit(request, id, 1, "print('甲')")
  await submit(request, id, 2, "print('乙')")
  const gate = hold()
  await page.route('**/commands', async (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    if (name === 'history') await gate.opened
    await route.continue()
  })
  await page.goto(addressOf(id))
  const { rows, cell, current, original } = on(page)
  await expect(original).toContainText('乙')
  await rows.first().click()
  // 列表先认下点了哪一格，右边说自己正忙，字还是原来的。
  await expect(current).toContainText("print('甲')")
  await expect(cell(2)).toHaveAttribute('aria-busy', 'true')
  await expect(original).toContainText('乙')
  gate.release()
  await expect(cell(1)).toContainText('甲')
  await expect(cell(2)).toHaveCount(0)
})

test('补取格子没有成：已经列出的各行还在，说出原因，重试就列全', async ({ page, request }) => {
  const id = await kernel(request, '补取')
  await submit(request, id, 1, 'x = 1')
  await page.goto(addressOf(id))
  const { rows } = on(page)
  await expect(rows).toHaveCount(1)
  await page.route('**/commands', (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    return name === 'contents' ? route.abort() : route.continue()
  })
  await submit(request, id, 2, 'x = 2')
  await expect(page.getByRole('alert')).toContainText('格子没有列全')
  await expect(rows.first()).toContainText('x = 1')
  await page.unroute('**/commands')
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(rows).toHaveCount(2)
})

test('守护进程重启以后，同一个号是另一台：原来那台的格子一行也不留', async ({
  page,
  request,
  daemon,
}) => {
  const id = await kernel(request, '原来的')
  for (const number of [1, 2, 3]) await submit(request, id, number, `old = ${number}`)
  await page.goto(addressOf(id))
  const { rows, cell } = on(page)
  await expect(rows).toHaveCount(3)
  await daemon.restart()
  expect(await kernel(request, '新来的')).toBe(id)
  await submit(request, id, 1, "print('新的')")
  await expect(page.locator('[data-header]')).toContainText('新来的', { timeout: 20_000 })
  await expect(rows).toHaveCount(1)
  await expect(cell(1)).toContainText('新的')
})

test('守护进程还是旧的一版：列不出格子照实说，最近一格与写一格照常', async ({ page, request }) => {
  const id = await kernel(request, '旧的')
  await submit(request, id, 1, "print('还看得到')")
  // 旧的一版没有 contents：从它交出的描述里去掉这一条。
  await page.route('**/object/descriptor?*', async (route) => {
    const response = await route.fetch()
    const body = await response.text()
    await route.fulfill({ response, body: body.replaceAll('"contents"', '"contents_later"') })
  })
  await page.goto(addressOf(id))
  const { original, editor, cell } = on(page)
  await expect(page.getByText('守护进程还是旧的一版，重启以后才列得出格子')).toBeVisible()
  await expect(original).toContainText('还看得到')
  await editor.fill("print('照常')")
  await editor.press('Control+Enter')
  await expect(cell(2)).toContainText('照常')
})
