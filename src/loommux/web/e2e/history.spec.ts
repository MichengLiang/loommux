/*
 * 翻这一生的历史：最近一格读活对象，被后来的格子覆盖以后才按号去取（src/pages/kernels/$id/use-entry.ts）。每条测试有自己的
 * 守护进程（e2e/fixtures.ts）。
 */
import type { Page } from '@playwright/test'

import { hold, kernel, submit } from './api.ts'
import { expect, test } from './fixtures.ts'

const original = (page: Page) => page.getByRole('region', { name: '原文', exact: true })
const cell = (page: Page, number: number) =>
  page.getByRole('region', { name: `In [${number}]`, exact: true })

/** 页面向 history 要过什么；asking 说这一次怎样答，不给就照常去问守护者。 */
async function watchHistory(page: Page, asking?: (values: object) => Promise<object | undefined>) {
  const asked: object[] = []
  await page.route('**/commands', async (route) => {
    const { name, values } = route.request().postDataJSON() as { name?: string; values?: object }
    if (name !== 'history') return route.continue()
    asked.push(values ?? {})
    const answer = await asking?.(values ?? {})
    await (answer === undefined ? route.continue() : route.fulfill({ json: { value: [answer] } }))
  })
  return asked
}

test('停在最近一格时不问历史；它被覆盖、历史还在路上的那一段，正在看的一个字不变', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '覆盖')
  await submit(request, id, 1, "print('留着')")
  const gate = hold()
  const asked = await watchHistory(page, async () => {
    await gate.opened
    return undefined
  })
  await page.goto(`/#/kernels/${id}?cell=1`)
  await expect(original(page)).toContainText('留着')
  const before = await cell(page, 1).textContent()
  expect(asked).toEqual([])

  await submit(request, id, 2, "print('后来的')")
  await expect.poll(() => asked).toEqual([{ first: 1, last: 1 }])
  await expect(cell(page, 1)).toHaveAttribute('aria-busy', 'true')
  expect(await cell(page, 1).textContent()).toBe(before)
  gate.release()
  await expect(cell(page, 1)).toHaveAttribute('aria-busy', 'false')
  expect(await cell(page, 1).textContent()).toBe(before)
})

test('历史里一直没有写下它的输出：照实说没有写下，不说它没有输出', async ({ page, request }) => {
  const id = await kernel(request, '没写下')
  await submit(request, id, 1, "print('甲')")
  await submit(request, id, 2, "print('乙')")
  // 记录线程没赶上：守护者交回的那一格 output 是 null，再问也还是。
  await watchHistory(page, async () => ({
    number: 1,
    ticket: 'cell-1',
    status: 'ok',
    error: null,
    full_output: false,
    started: null,
    finished: null,
    notices: [],
    source: "print('甲')",
    output: null,
  }))
  await page.goto(`/#/kernels/${id}?cell=1`)
  await expect(cell(page, 1)).toContainText('历史里还没有写下这一格的输出', { timeout: 20_000 })
})

test('子 kernel 的号里有斜杠：在页面上交的一格、Agent 读到的那一页，都是那一台的', async ({
  page,
  request,
}) => {
  const child = await kernel(request, '跑测试', await kernel(request, '主刀'))
  await page.goto(`/#/kernels/${encodeURIComponent(child)}`)
  const editor = page.getByRole('form', { name: '写一格' }).getByRole('textbox')
  // 那一台自己说它是几号：守护者拉起它时把号写进它的环境。
  await editor.fill("import os; print('我是', os.environ['LOOMMUX_KERNEL'])")
  await editor.press('Control+Enter')
  await expect(original(page)).toContainText(`我是 ${child}`)
  await page.getByRole('button', { name: 'Agent 读到的' }).click()
  await expect(page.getByRole('region', { name: 'Agent 读到的', exact: true })).toContainText(
    new RegExp(`In \\[1\\] · .*我是 ${child}`, 's'),
  )
})
