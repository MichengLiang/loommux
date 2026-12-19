/*
 * 翻这一生的历史：最近一格读活对象，被后来的格子覆盖以后才按号去取（src/pages/kernels/$id/use-entry.ts）。kernel 由每条用例的世界给
 * （e2e/test.ts 的 keeper）；在页面上交的一格真的交给了那一台，要真守护者才证明得了，在 e2e-daemon/kernel.spec.ts。
 */
import type { Page } from '@playwright/test'

import { on } from './kernel-page.ts'
import { expect, hold, test } from './test.ts'

/** 页面向 history 要过什么；gate 给了时，history 的回答等它打开再放行。 */
async function watchHistory(page: Page, gate?: ReturnType<typeof hold>) {
  const asked: object[] = []
  await page.route('**/commands', async (route) => {
    const { name, values } = route.request().postDataJSON() as { name?: string; values?: object }
    if (name === 'history') {
      asked.push(values ?? {})
      await gate?.opened
    }
    await route.fallback()
  })
  return asked
}

test('停在最近一格时不问历史；它被覆盖、历史还在路上的那一段，正在看的一个字不变', async ({
  page,
  keeper,
}) => {
  const kernel = keeper.kernel('覆盖')
  kernel.run("print('留着')", '留着\n')
  const gate = hold()
  const asked = await watchHistory(page, gate)
  await page.goto(`/#/kernels/${kernel.id}?cell=1`)
  const { original, cell } = on(page)
  await expect(original).toContainText('留着')
  const before = await cell(1).textContent()
  expect(asked).toEqual([])

  kernel.run("print('后来的')", '后来的\n')
  await expect.poll(() => asked).toEqual([{ first: 1, last: 1 }])
  await expect(cell(1)).toHaveAttribute('aria-busy', 'true')
  expect(await cell(1).textContent()).toBe(before)
  gate.release()
  await expect(cell(1)).toHaveAttribute('aria-busy', 'false')
  expect(await cell(1).textContent()).toBe(before)
})

test('历史里一直没有写下它的输出：照实说没有写下，不说它没有输出', async ({ page, keeper }) => {
  const kernel = keeper.kernel('没写下')
  kernel.run("print('甲')", '甲\n')
  kernel.run("print('乙')", '乙\n')
  // 记录线程没赶上：守护者交回的那一格 output 是 null，再问也还是。页面隔一会儿再问，问够了才照实说（约两秒）。
  kernel.unwritten(1)
  await page.goto(`/#/kernels/${kernel.id}?cell=1`)
  await expect(on(page).cell(1)).toContainText('历史里还没有写下这一格的输出', { timeout: 10_000 })
})
