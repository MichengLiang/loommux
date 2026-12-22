/*
 * Kernel 详情页取数不顺的时候：还在路上、没有取成、守护进程太旧。kernel 由每条用例的世界给（e2e/test.ts 的 keeper）；守护者重启以后
 * 同一个号是另一台，要真守护者才证明得了，在 e2e-daemon/kernel.spec.ts。
 */
import { addressOf, on } from './kernel-page.ts'
import { expect, hold, test } from './test.ts'

test('要换上的一格还在路上时，画面仍是原来那一格；到了整块换掉', async ({ page, keeper }) => {
  const kernel = keeper.kernel('路上')
  kernel.run("print('甲')", '甲\n')
  kernel.run("print('乙')", '乙\n')
  const gate = hold()
  await page.route('**/commands', async (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    if (name === 'history') await gate.opened
    await route.fallback()
  })
  await page.goto(addressOf(kernel.id))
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

test('补取格子没有成：已经列出的各行还在，说出原因，重试就列全', async ({ page, keeper }) => {
  const kernel = keeper.kernel('补取')
  kernel.run('x = 1')
  await page.goto(addressOf(kernel.id))
  const { rows } = on(page)
  await expect(rows).toHaveCount(1)
  await page.route('**/commands', (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    return name === 'contents' ? route.abort() : route.fallback()
  })
  kernel.run('x = 2')
  // 只读的命令，断在路上就是没有取到；不说“不知道它执行了没有”，读的人会以为说的是那一格。
  await expect(page.getByRole('alert')).toContainText('格子没有列全：没有收到回答')
  await expect(rows.first()).toContainText('x = 1')
  await page.unroute('**/commands')
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(rows).toHaveCount(2)
})

test('取旧的一格时断在路上：说没有取到，重试就画出来', async ({ page, keeper }) => {
  const kernel = keeper.kernel('旧格子')
  kernel.run("print('甲')", '甲\n')
  kernel.run('x = 2')
  await page.route('**/commands', (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    return name === 'history' ? route.abort() : route.fallback()
  })
  await page.goto(addressOf(kernel.id, '?cell=1'))
  await expect(page.getByRole('alert')).toContainText('第 1 格没有取到：没有收到回答')
  await page.unroute('**/commands')
  await page.getByRole('button', { name: '重试' }).click()
  await expect(on(page).cell(1)).toContainText('甲')
})

test('守护进程还是旧的一版：列不出格子照实说，最近一格与写一格照常', async ({
  page,
  keeper,
  world,
}) => {
  const kernel = keeper.kernel('旧的')
  kernel.run("print('还看得到')", '还看得到\n')
  // 旧的一版没有 contents：从它交出的描述里去掉这一条。
  await page.route('**/object/descriptor?*', async (route) => {
    const { pathname, search } = new URL(route.request().url())
    const response = await world.fetch(`${pathname}${search}`)
    const body = (await response.text()).replaceAll('"contents"', '"contents_later"')
    await route.fulfill({ status: response.status, contentType: 'application/json', body })
  })
  await page.goto(addressOf(kernel.id))
  const { original, editor, cell } = on(page)
  await expect(page.getByText('守护进程还是旧的一版，重启以后才列得出格子')).toBeVisible()
  await expect(original).toContainText('还看得到')
  await editor.fill("print('照常')")
  await editor.press('Control+Enter')
  await expect(cell(2)).toContainText('照常')
})
