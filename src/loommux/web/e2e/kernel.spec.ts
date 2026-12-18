/// <reference lib="dom" />
/*
 * Kernel 详情页：一屏里左边是这一生的格子，右边是正在看的这一格，最下面写一格（docs/explanation/pages.rst 的“Kernel 详情：
 * 一屏里的三栏”）。每条测试有自己的守护进程（e2e/fixtures.ts）。
 */
import type { Page } from '@playwright/test'

import { kernel, state, submit } from './api.ts'
import { expect, test } from './fixtures.ts'
import { addressOf, busy, GATE, on, open, send } from './kernel-page.ts'

/** 几个框此刻的位置与大小；框动没动，看它们一不一样。 */
const frames = (page: Page) =>
  page.evaluate(() =>
    [
      '[data-slot=compare]',
      '[data-slot=compare] h3',
      '[aria-label="代码"][tabindex]',
      'form[aria-label="写一格"]',
      'nav[aria-label="格子"] li',
    ].map((selector) => {
      const { x, y, width, height } = document.querySelector(selector)!.getBoundingClientRect()
      return { selector, x, y, width, height }
    }),
  )

test('从列表点进来看一台；子 kernel 的号里有斜杠，地址与面包屑都认得', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '主刀')
  const child = await kernel(request, '跑测试', id)
  await submit(request, child, 1, "print('孩子')")

  await page.goto('/#/kernels')
  await page.getByRole('link', { name: `${child} 跑测试` }).click()
  await expect(page).toHaveURL(new RegExp(`#/kernels/${encodeURIComponent(child)}$`))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(child)
  await expect(page.locator('[data-header]')).toContainText('跑测试')
  await expect(on(page).original).toContainText('孩子')
  await on(page).rows.first().click()
  await expect(page).toHaveURL(new RegExp(`${encodeURIComponent(child)}\\?cell=1$`))

  await page.getByRole('navigation', { name: '所在位置' }).getByRole('link').click()
  await expect(page).toHaveURL(/#\/kernels$/)
})

test('长短不同的格子之间换：框一像素不动，整页不滚，每一格都从头读', async ({ page, request }) => {
  const id = await kernel(request, '长短')
  await submit(request, id, 1, 'x = 1')
  await submit(request, id, 2, 'for i in range(3000): print(i)')
  const long = Array.from({ length: 200 }, (_, n) => `a${n} = ${n}`).join('\n')
  await submit(request, id, 3, `${long}\nfor i in range(500): print(i)`)
  await page.goto(addressOf(id))
  const { rows, cell, original, code } = on(page)
  await expect(rows).toHaveCount(3)
  await expect(cell(3)).toBeVisible()
  const before = await frames(page)

  await rows.nth(1).click()
  await expect(cell(2)).toContainText('3,000 行')
  await expect(original.getByText('0', { exact: true })).toBeInViewport()
  expect(await frames(page)).toEqual(before)
  await original.evaluate((node) => node.scrollTo(0, 500))
  await rows.nth(2).click()
  await expect(cell(3)).toBeVisible()
  expect(await original.evaluate((node) => node.scrollTop)).toBe(0)
  expect(await frames(page)).toEqual(before)
  await rows.nth(0).click()
  await expect(cell(1)).toContainText('没有输出')
  expect(await frames(page)).toEqual(before)
  await rows.nth(1).click()
  await original.focus()
  await page.keyboard.press('End')
  await expect(original.getByText('2999', { exact: true })).toBeInViewport()
  // 再长的也只画看得见的几十行。
  expect(await original.locator('[data-index]').count()).toBeLessThan(120)
  await rows.nth(2).click()
  await expect(code).toContainText('a199 = 199')
  expect(await frames(page)).toEqual(before)
  expect(
    await page.evaluate(() => {
      const main = document.querySelector('main')!
      return main.scrollHeight - main.clientHeight
    }),
  ).toBe(0)
})

test('格子多得一屏放不下：打开时最新一格的那一行看得见，来了新的仍看得见', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '很多格')
  for (let number = 1; number <= 30; number += 1)
    await submit(request, id, number, `第几格 = ${number}`)
  await page.goto(addressOf(id))
  const { rows, current } = on(page)
  await expect(rows).toHaveCount(30)
  await expect(current).toContainText('第几格 = 30')
  // 列表上下两头粘着控件：看得见，是说没有被它们盖住。
  const clear = () =>
    current.evaluate((node) => {
      const { x, y, width, height } = node.getBoundingClientRect()
      return [y + 2, y + height - 2].every((at) =>
        node.contains(document.elementFromPoint(x + width / 2, at)),
      )
    })
  await expect.poll(clear).toBe(true)
  await submit(request, id, 31, '第几格 = 31')
  await expect(current).toContainText('第几格 = 31')
  await expect.poll(clear).toBe(true)
})

test('输出在长：框不动，跟着最新的往下走，跑完以后仍在原处', async ({ page, request }) => {
  const id = await kernel(request, '在长')
  await send(request, id, 'submit', `print('开头')\n${GATE}\nfor i in range(400): print('行', i)`)
  await page.goto(addressOf(id))
  const { original, cell, rows } = on(page)
  await expect(original).toContainText('开头')
  await expect(rows).toHaveCount(1)
  const before = await frames(page)
  await open(request, id)
  await expect(cell(1)).toContainText('成功')
  await expect(original).toContainText('行 399')
  expect(await frames(page)).toEqual(before)
  await expect
    .poll(() => original.evaluate((node) => node.scrollHeight - node.clientHeight - node.scrollTop))
    .toBeLessThan(2)
})

test('很长的输出：颜色跨行延续，空行复制得到', async ({ page, request }) => {
  const id = await kernel(request, '颜色')
  // 第一行打开红色，一直没有关：翻到末尾，没画过的那些行上的颜色也要算在内。
  await submit(request, id, 1, `print('\\x1b[31m开头'); print('行\\n' * 3000); print('末尾')`)
  await page.goto(addressOf(id))
  const { original } = on(page)
  await original.focus()
  await page.keyboard.press('End')
  const last = original.getByText('末尾', { exact: true })
  await expect(last).toBeInViewport()
  await expect(last).toHaveClass(/text-red/)
  const copied = await original.evaluate((node) => {
    document.getSelection()!.selectAllChildren(node)
    return document.getSelection()!.toString()
  })
  expect(copied.trim()).toMatch(/行\n\n末尾$/)
})

test('停在旧的一格时来了新的：正在看的与已有各行都不动，按“最新”接着跟', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '停着')
  await submit(request, id, 1, "print('甲')")
  await submit(request, id, 2, "print('乙')")
  await page.goto(addressOf(id))
  const { rows, current, original, cell } = on(page)
  await expect(original).toContainText('乙')
  await rows.first().click()
  await expect(original).toContainText('甲')
  const before = await frames(page)

  await submit(request, id, 3, "print('丙')")
  await expect(rows).toHaveCount(3)
  await expect(current).toContainText("print('甲')")
  await expect(original).toContainText('甲')
  expect(await frames(page)).toEqual(before)
  await page.getByRole('button', { name: '最新 · 又来了 1 格' }).click()
  await expect(cell(3)).toContainText('丙')
  await expect(page).toHaveURL(new RegExp(`#/kernels/${id}$`))
  // 接着跟：再来一格就跟过去。
  await submit(request, id, 4, "print('丁')")
  await expect(cell(4)).toContainText('丁')
  await expect(current).toContainText("print('丁')")
})

test('Agent 读到的：与门交回的逐字相同，换一格视图留着，省略了的说出来，刷新回到同一格', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '两种看法')
  const ask = async (source: string) =>
    (await request.post(`/kernels/${id}/cell`, { data: { source, timeout: 30 } })).text()
  const short = await ask("print('\\x1b[32m绿\\x1b[0m')")
  const long = await ask("for i in range(3000): print(i, 'y' * 50)")
  expect(long).toContain('输出已省略')

  await page.goto(addressOf(id, '?cell=1'))
  const { rows, original, agent, toAgent, cell } = on(page)
  await expect(original).toHaveText(/^绿\s*$/)
  await toAgent.click()
  // textContent 不折叠空白：比的是逐字。
  await expect.poll(() => agent.evaluate((node) => node.textContent)).toBe(short)
  await rows.nth(1).click()
  await expect.poll(() => agent.evaluate((node) => node.textContent)).toBe(long)
  await expect(cell(2)).toContainText('太长，已省略')
  await expect(page).toHaveURL(/\?cell=2&view=agent$/)
  await page.reload()
  await expect(cell(2)).toBeVisible()
  await expect.poll(() => agent.evaluate((node) => node.textContent)).toBe(long)
  await page.getByRole('button', { name: '原文' }).click()
  await expect(original).toContainText('y'.repeat(50))
})

test('复制输出：看着哪一种就复制哪一种的全部；代码也能整份复制', async ({
  page,
  request,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const id = await kernel(request, '复制')
  const source = "print('\\x1b[32m绿\\x1b[0m\\n'); [print(i, 'y' * 50) for i in range(3000)];"
  const read = await (
    await request.post(`/kernels/${id}/cell`, { data: { source, timeout: 30 } })
  ).text()
  await submit(request, id, 2, 'x = 1')
  await page.goto(addressOf(id, '?cell=1'))
  const { original, agent, toAgent, rows, cell } = on(page)
  const copy = page.getByRole('button', { name: '复制输出' })
  const copied = () => page.evaluate(() => navigator.clipboard.readText())
  const whole = ['绿', '', ...Array.from({ length: 3000 }, (_, i) => `${i} ${'y'.repeat(50)}`)]

  await expect(original).toContainText('绿')
  await copy.click()
  await expect.poll(copied).toBe(whole.join('\n'))
  await page.getByRole('button', { name: '复制代码' }).click()
  await expect.poll(copied).toBe(source)
  await original.focus()
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.press('ControlOrMeta+c')
  await expect.poll(copied).toBe(whole.join('\n'))

  await toAgent.click()
  await expect(agent).toContainText('输出已省略')
  await copy.click()
  await expect.poll(copied).toBe(read)
  await page.getByRole('button', { name: '原文' }).click()

  // 没有输出的一格，没有东西可复制。
  await rows.nth(1).click()
  await expect(cell(2)).toContainText('没有输出')
  await expect(copy).toHaveCount(0)
})

test('停在还没有的一格上：说没有；数到它时当场画出来，又来了几格也数得对', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '从头数')
  await page.goto(addressOf(id, '?cell=2'))
  const { cell, rows } = on(page)
  await expect(page.getByText('这一生没有第 2 格')).toBeVisible()
  for (const number of [1, 2, 3]) await submit(request, id, number, `print('第', ${number})`)
  await expect(rows).toHaveCount(3)
  await expect(cell(2)).toContainText('第 2')
  await expect(page.getByRole('button', { name: '最新 · 又来了 3 格' })).toBeVisible()
})

test('监视各一行，右边是它的输出；登记它的那一格点得过去', async ({ page, request }) => {
  const id = await kernel(request, '监视')
  const source = `import anyio, pathlib
async def train():
    print('第一轮')
    while not pathlib.Path('gate').exists(): await anyio.sleep(0.02)
    print('收工')
watches.start('train', train(), background=True, done_within=600);`
  await submit(request, id, 1, source)
  await submit(request, id, 2, 'x = 1')
  await page.goto(addressOf(id))
  await page.getByRole('button', { name: '监视 1' }).click()
  const { original, cell } = on(page)
  const watch = page.getByRole('region', { name: '监视 train' })
  await expect(original).toContainText('第一轮')
  await expect(watch).toContainText('运行中')
  await open(request, id)
  await expect(original).toContainText('收工')
  await expect(watch).toContainText('成功')
  await watch.getByRole('link', { name: 'In [1] 登记' }).click()
  await expect(cell(1)).toContainText('watches.start')
})

test('“更多”顶上写着这台的工作目录、进程号、第几次拉起与版本；工作目录写全，拖着选得中', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '细节')
  await page.goto(addressOf(id))
  await page.getByRole('button', { name: '更多' }).click()
  const about = page.getByRole('group', { name: '这台 Kernel' })
  const now = await state(request, id)
  for (const value of [now.cwd, now.pid, now.launch, now.python, now.ipython])
    await expect(about.getByText(String(value), { exact: true })).toBeVisible()
  const cwd = about.getByText(now.cwd, { exact: true })
  const { x, y, width, height } = (await cwd.boundingBox())!
  await page.mouse.move(x + 1, y + 4)
  await page.mouse.down()
  await page.mouse.move(x + width - 1, y + height - 4, { steps: 5 })
  await page.mouse.up()
  expect(await page.evaluate(() => window.getSelection()!.toString())).toContain(
    now.cwd.slice(1, 12),
  )
  await expect(page.getByRole('menuitem', { name: '重启' })).toBeVisible()
})

test('页头：中断只在执行时按得了；重启以后格子从头数，原来那一格说没有；回收以后说没有这台', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '生灭')
  await submit(request, id, 1, "print('上一生')")
  await submit(request, id, 2, 'x = 1')
  await page.goto(addressOf(id))
  const { rows, cell, original } = on(page)
  const interrupt = page.getByRole('button', { name: '中断' })
  const more = page.getByRole('button', { name: '更多' })
  await expect(rows).toHaveCount(2)
  await expect(interrupt).toHaveAttribute('aria-disabled', 'true')
  await send(request, id, 'submit', GATE)
  await busy(request, id)
  const before = await interrupt.boundingBox()
  await interrupt.click()
  await expect(cell(3)).toContainText('KeyboardInterrupt')
  await expect(interrupt).toHaveAttribute('aria-disabled', 'true')
  expect(await interrupt.boundingBox()).toEqual(before)

  await more.click()
  await page.getByRole('menuitem', { name: '重启' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: '重启' }).click()
  await expect(page.getByText('还没有格子，在下面写一格')).toBeVisible({ timeout: 30_000 })
  await expect(rows).toHaveCount(0)
  await submit(request, id, 1, "print('这一生')")
  await expect(original).toContainText('这一生')
  await expect(rows).toHaveCount(1)
  await page.goto(addressOf(id, '?cell=2'))
  await expect(page.getByText('这一生没有第 2 格')).toBeVisible()
  await page.getByRole('link', { name: '看最新一格' }).click()
  await expect(original).toContainText('这一生')

  await more.click()
  await page.getByRole('menuitem', { name: '回收' }).click()
  const recycle = page.getByRole('alertdialog').getByRole('button', { name: '回收' })
  await expect(recycle).toBeVisible()
  // 打开确认以后有人用过它：被拒，焦点还在按钮上，再按一次照新的最后操作收。
  await send(request, id, 'look', '1')
  await expect.poll(async () => (await state(request, id)).glance?.status).toBe('ok')
  await recycle.click()
  await expect(page.getByRole('alertdialog').getByRole('alert')).toContainText('又被操作过')
  await expect(recycle).toBeFocused()
  await recycle.click()
  await expect(page.getByText(`没有 ${id} 号 kernel`)).toBeVisible({ timeout: 30_000 })
})

for (const [width, height] of [
  [900, 800],
  [390, 844],
] as const)
  test(`${width} 宽放不下列表：前后按钮换格，写一格仍在最下面，横向不溢出`, async ({
    page,
    request,
  }) => {
    const id = await kernel(request, '窄')
    await submit(request, id, 1, "print('甲')")
    await submit(request, id, 2, "for i in range(300): print('乙', i)")
    await page.setViewportSize({ width, height })
    await page.goto(addressOf(id))
    const { cell, form } = on(page)
    await expect(cell(2)).toContainText('300 行')
    // 代码与输出上下排，两块一起放得下，不用再滚一层。
    expect(await cell(2).evaluate((node) => node.scrollHeight - node.clientHeight)).toBe(0)
    const before = await form.boundingBox()
    expect(before!.y + before!.height).toBeLessThanOrEqual(height)
    await page.getByRole('button', { name: '前一格' }).click()
    await expect(cell(1)).toContainText('甲')
    expect(await form.boundingBox()).toEqual(before)
    await expect(page.getByRole('button', { name: '前一格' })).toBeDisabled()
    await page.getByRole('button', { name: '后一格' }).click()
    await expect(cell(2)).toBeVisible()
    expect(
      await page.evaluate(() => {
        const main = document.querySelector('main')!
        return main.scrollWidth - main.clientWidth
      }),
    ).toBe(0)
    await expect(page.getByRole('button', { name: '更多' })).toBeInViewport({ ratio: 1 })
  })
