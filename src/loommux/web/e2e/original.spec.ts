/// <reference lib="dom" />
/*
 * 原文那一栏取历史的那一段：不拿一句“正在取”把读者正在看的正文换掉。
 *
 * 与 history.spec.ts 是同一件事的两面：那边管“什么时候取哪一格、取回来的是哪一格”，
 * 这边管“取的那一段屏幕上画什么”。分开放是因为 history.spec.ts 已经贴着 .oxlintrc.json 的 max-lines 上限（400，跳过空行
 * 与注释），再加一条就红（probe.spec.ts 也是这么分出来的）。
 *
 * 引用 dom 是为了逐帧读那一栏里的话：e2e 的 tsconfig 只有 ES2023（跑在 Node 上，页面里的东西本来不在这一侧的类型里）。
 */
import { expect, test } from './fixtures.ts'

import type { Page } from '@playwright/test'

import { hold, kernel, submit } from './api.ts'

/** 逐帧采到的原文那一栏：头里那一行（票号、行数、字数）、正文还在不在、有没有那句“正在取”。 */
interface KeptFrame {
  header: string
  text: boolean
  placeholder: boolean
}

/** 等原文那一栏再采到 8 帧：用帧数量这一段，不用墙钟。 */
async function sampleMore(page: Page) {
  const frames = () => (window as unknown as { steady: { frames: unknown[] } }).steady.frames.length
  const before = await page.evaluate(frames)
  await page.waitForFunction(
    (from) =>
      (window as unknown as { steady: { frames: unknown[] } }).steady.frames.length >= from + 8,
    before,
  )
}

test('原文：槽位被后来的格子换了、历史还在路上时不闪，画的是上一次落定的那一份', async ({
  page,
  request,
}) => {
  const name = 'steady'
  await kernel(request, name)

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: name }).click()
  await page.getByLabel('代码').fill("print('\\n'.join(['kept', 'kept again', 'kept once more']))")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText('kept once more', {
    timeout: 20_000,
  })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('kept once more')
  const header = original.locator('h2')
  // 落定的那一份：三行输出，行数与字数都在。下面每一帧都要和这一行走的一模一样。
  const settled = (await header.textContent()) ?? ''
  expect(settled).toContain('3 行，')
  expect(settled).toContain(' 字')

  // 从交第二格之前就开始逐帧采：取历史的那一段里，正文与头都不许变。
  await original.evaluate((node) => {
    const frames: KeptFrame[] = []
    const sampling = { frames, stop: false }
    ;(window as unknown as { steady: typeof sampling }).steady = sampling
    const tick = () => {
      if (sampling.stop) return
      const text = node.textContent
      frames.push({
        header: node.querySelector('h2')?.textContent ?? '',
        text: text.includes('kept once more'),
        placeholder: text.includes('正在凭票号取'),
      })
      requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  })

  /*
    把要取的那一格的历史按住，采够了帧再放（等于一台慢一点的守护者）：取回来的是同一张票、同一段正文，这一段里屏幕一帧都
    不许换成“正在取”。由用例放开，不按时长：机器慢时，按住 300ms 可能在页面采到那一段之前就放开了。
  */
  const asked: Record<string, unknown>[] = []
  const held = hold()
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history' && body.values?.ticket === 'cell-1') {
      asked.push(body.values)
      await held.opened
      await route.continue()
      return
    }
    await route.continue()
  })

  // 别人从外面交一格：槽位不再认 cell-1，原文这一栏这才凭票号去取。
  await submit(request, name, 2, "print('second')")
  await expect.poll(() => asked.length, { timeout: 20_000 }).toBe(1)
  // 请求在路上：按住的这一段里采够几帧，再放开；取回来以后再采几帧：落地的那一版也不许和刚才不一样。
  await sampleMore(page)
  const fetched = page.waitForResponse(
    (response) => response.request().postData()?.includes('cell-1') === true,
  )
  held.release()
  await (await fetched).finished()
  await sampleMore(page)
  const frames = await page.evaluate(() => {
    const sampling = (window as unknown as { steady: { frames: KeptFrame[]; stop: boolean } })
      .steady
    sampling.stop = true
    return sampling.frames
  })

  // 采到了，而且真的取过这一格（只问一次：取回来就有输出，不必轮询）。
  expect(asked).toEqual([{ ticket: 'cell-1' }])
  expect(frames.length).toBeGreaterThan(8)
  // 逐帧看：一次都没有那句占位，正文一直在，头里那一行（票号、行数、字数）每帧都是落定的那一份。
  expect(frames.filter((frame) => frame.placeholder)).toEqual([])
  expect(frames.filter((frame) => !frame.text)).toEqual([])
  expect([...new Set(frames.map((frame) => frame.header))]).toEqual([settled])

  // 取回来以后仍是同一份。
  await expect(header).toContainText('cell-1')
  await expect(original).toContainText('kept once more')
  await expect(header).toContainText('3 行')
})

test('换了 kernel：上一个 kernel 交出去的那一页与它的原文都不再拿来对照', async ({
  page,
  request,
}) => {
  /*
    两个 kernel 都会有一格 cell-1：票号只在一个 kernel 里唯一，光看票号分不出是哪一家的格子。所以拿正文分辨——
    换过去以后右边画的必须是新 kernel 那一格，不是刚交完的那一份。
  */
  const first = 'switcha'
  const second = 'switchb'
  await kernel(request, first)
  await kernel(request, second)
  await submit(request, second, 1, "print('bbbb')")

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: first }).click()
  await page.getByLabel('代码').fill("print('aaaa')")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText('aaaa', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('aaaa')

  // 换 kernel：那一页说的是 switcha 的格子，留在左边会让读者以为它是对面这一格的。
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: second }).click()
  await expect(page.getByText('Agent 原样收到的那一页会出现在这里')).toBeVisible()
  await expect(original).toContainText('bbbb')
  await expect(original).not.toContainText('aaaa')
})
