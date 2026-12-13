/// <reference lib="dom" />
/*
 * Kernel 详情页：一屏里左边是这一生的格子，右边是正在看的这一格，最下面写一格（docs/explanation/pages.rst 的“Kernel 详情：
 * 一屏里的三栏”）。每条测试有自己的守护进程（e2e/fixtures.ts）。
 */
import type { APIRequestContext, Page } from '@playwright/test'

import { hold, kernel, state, submit } from './api.ts'
import { expect, test } from './fixtures.ts'

const addressOf = (id: string, query = '') => `/#/kernels/${encodeURIComponent(id)}${query}`

/** 这一页上的几处：列表、正在看的那一格、写一格。 */
const on = (page: Page) => {
  const form = page.getByRole('form', { name: '写一格' })
  return {
    rows: page.getByRole('navigation', { name: '格子' }).getByRole('link'),
    current: page.getByRole('navigation', { name: '格子' }).locator('[aria-current]'),
    cell: (number: number) => page.getByRole('region', { name: `In [${number}]`, exact: true }),
    code: page.getByRole('region', { name: '代码', exact: true }),
    original: page.getByRole('region', { name: '原文', exact: true }),
    agent: page.getByRole('region', { name: 'Agent 读到的', exact: true }),
    toAgent: page.getByRole('button', { name: 'Agent 读到的' }),
    form,
    editor: form.getByRole('textbox'),
    run: form.getByRole('button', { name: '运行' }),
    glance: form.getByRole('button', { name: '看一眼' }),
    said: form.getByRole('status'),
  }
}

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

/** 一格停在一扇由用例打开的门前：kernel 的工作目录里出现 ``gate`` 这个文件才往下走。 */
const GATE = `import pathlib, time
while not pathlib.Path('gate').exists(): time.sleep(0.02)`

const send = async (request: APIRequestContext, id: string, name: string, source: string) =>
  expect((await request.post(`/objects/${id}/commands/${name}`, { data: { source } })).ok()).toBe(
    true,
  )

const open = (request: APIRequestContext, id: string) =>
  send(request, id, 'look', "import pathlib; pathlib.Path('gate').touch()")

const busy = (request: APIRequestContext, id: string) =>
  expect.poll(async () => (await state(request, id)).cell?.status).toBe('running')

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
  await expect(original).toContainText('1999')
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
  await original.getByRole('button', { name: '后面还有 1,000 行' }).click()
  await expect(original).toContainText('2999')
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

test('写一格：运行以后回到最新一格；忙着时说得出为什么不收，字还在，看一眼照样有结果', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '键盘')
  await submit(request, id, 1, "print('先')")
  await page.goto(addressOf(id, '?cell=1'))
  const { form, editor, run, glance, said, cell, original } = on(page)
  await editor.fill("print('我写的')")
  await editor.press('Shift+Enter')
  await expect(cell(2)).toContainText('我写的')
  await expect(editor).not.toContainText('我写的')
  await expect(page).toHaveURL(new RegExp(`#/kernels/${id}$`))

  await send(request, id, 'submit', GATE)
  await busy(request, id)
  await expect(run).toHaveAttribute('aria-disabled', 'true')
  await editor.fill('21 * 2')
  const before = await form.boundingBox()
  await editor.press('Control+Enter')
  await expect(said).toHaveClass(/text-destructive-foreground/)
  await expect(said).toContainText('正在执行')
  await expect(editor).toContainText('21 * 2')
  expect(await form.boundingBox()).toEqual(before)

  await glance.click()
  await expect(page).toHaveURL(/\?look=latest$/)
  await expect(original).toContainText('42')
  await expect(editor).toContainText('21 * 2')
  // 草稿活在这个标签页里。
  await page.reload()
  await expect(editor).toContainText('21 * 2')
  await open(request, id)
})

test('监视各一行，右边是它的输出；登记它的那一格点得过去', async ({ page, request }) => {
  const id = await kernel(request, '监视')
  const source = `import anyio, pathlib
async def train():
    print('第一轮')
    while not pathlib.Path('gate').exists(): await anyio.sleep(0.02)
    print('收工')
watches.start('train', train(), remind=600);`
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
  await page.getByRole('alertdialog').getByRole('button', { name: '回收' }).click()
  await expect(page.getByText(`没有 ${id} 号 kernel`)).toBeVisible({ timeout: 30_000 })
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
    await expect(cell(2)).toContainText('乙 299')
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
