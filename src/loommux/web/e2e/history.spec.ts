/*
 * Agent 视角右边的原文：只在槽位已经不认这一格时才问历史，取不到时说得出为什么。每条测试有自己的守护进程
 * （e2e/fixtures.ts）。
 */
import { expect, test } from './fixtures.ts'

import { kernel, state, submit } from './api.ts'
import { optionOf } from './locate.ts'

test('原文：槽位还认这一格时不问历史、不轮询；槽位被后来的格子夺走才按票号取', async ({
  page,
  request,
}) => {
  const id = await kernel(request, 'quill')

  const asked: Record<string, unknown>[] = []
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history') asked.push(body.values ?? {})
    await route.continue()
  })

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, id).click()
  await page.getByLabel('代码').fill("print('first')")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText('first', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('first')

  /*
    槽位还认这一格：原文就在手上，一次历史都不问，也就不轮询。“没有发过”只能看一段时间：轮询的缺陷只在这一秒里才现形，
    又没有一个“已经决定不问了”的事实可以等。这一秒只会漏报（机器慢时轮询的间隔可能落在窗口之外），不会在没有缺陷时
    失败（docs/explanation/testing.rst 的“判据只取决于被测的树”第 4 条）。
  */
  await page.waitForTimeout(1_000)
  expect(asked).toEqual([])

  // 别人交了第二格，槽位不再认它：这才凭票号去取，取到的仍是刚才交的那一格。
  await submit(request, id, 2, "print('second')")
  await expect(original).toContainText('first')
  await expect
    .poll(async () => asked.filter((values) => values.ticket === 'cell-1').length, {
      timeout: 20_000,
    })
    .toBeGreaterThan(0)
})

test('一眼被拒时右栏仍是上一眼：没有交回一页，就按敲的那条路读', async ({ page, request }) => {
  const id = await kernel(request, 'squint')
  // 槽位里先放一格：没有这一页时，按槽位读就会拿它冒充那一眼。
  await submit(request, id, 1, "print('cell')")

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, id).click()
  await page.getByLabel('代码').fill('1 + 2')
  await page.getByRole('button', { name: '看一眼并等' }).click()
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('look-1')

  /*
    重启之后 kernel 还在起：这一眼被门拒掉（409），没有交回一页，也就没有 Loommux-Slot。
    那一刻右边读的仍是上一眼——问的是一眼就看上一眼，不是拿槽位里 cell-1 冒充。
  */
  await expect.poll(async () => (await state(request, id)).status, { timeout: 30_000 }).toBe('idle')
  const restarted = await request.post(`/objects/${id}/commands/restart`, { data: {} })
  expect(restarted.ok()).toBe(true)
  await page.getByRole('button', { name: '看一眼并等' }).click()
  await expect(page.getByRole('heading', { name: /HTTP 409/ })).toBeVisible({ timeout: 20_000 })
  await expect(original).toContainText('look-1')
  await expect(original).toContainText('1 行，2 字')
  await expect(original).not.toContainText('cell-1')
})

test('历史里一再没有写下的输出：说历史里还没有写下，不拿它正在跑冒充', async ({
  page,
  request,
}) => {
  const id = await kernel(request, 'tardy')

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, id).click()
  await page.getByLabel('代码').fill("print('first')")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText('first', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('first')

  /*
    记录线程一直没把输出写进这一格的历史：再交一格把槽位换掉，原文这一栏才会凭票号去问历史，而历史一再交回
    output: null（useEntry 追 40 次、约 4 秒后放弃）。那一刻说的必须是“历史里还没有写下”，不许再说“它正在跑”：
    槽位被换掉说明这一格必然已经结束（kernel 一次只执行一格、忙时拒收）。
  */
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history' && typeof body.values?.ticket === 'string') {
      const ticket = body.values.ticket
      await route.fulfill({
        json: { value: [{ number: 1, ticket, source: "print('first')", output: null }] },
      })
      return
    }
    await route.continue()
  })
  await submit(request, id, 2, "print('second')")

  await expect(original).toContainText('历史里还没有写下这一格的输出', { timeout: 20_000 })
  await expect(original).not.toContainText('它正在跑')
})

test('跑完却没有输出的格子：原文说没有输出，不是还没有写下', async ({ page, request }) => {
  const id = await kernel(request, 'silent')

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, id).click()
  await page.getByLabel('代码').fill('x = 1')
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText(/In \[1\]/, { timeout: 20_000 })

  // 这一格跑完了、output 是空的一串：说“没有输出”，不是“还没有写下”（那是还在跑或进程死在这一格的说法）。
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('这一格没有输出。')
  await expect(original).not.toContainText('还没有写下输出')
})
