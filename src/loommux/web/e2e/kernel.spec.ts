/// <reference lib="dom" />
/*
 * Kernel 详情页：一屏里左边是这一生的格子，右边是正在看的这一格，最下面写一格（docs/explanation/pages.rst 的“Kernel 详情：
 * 一屏里的三栏”）。kernel 此刻的样子由每条用例的世界给（e2e/test.ts 的 keeper）；中断、重启、回收与 Agent 读到的那一页怎样写要真
 * 守护者才证明得了，在 e2e-daemon/kernel.spec.ts。
 */
import type { Locator, Page } from '@playwright/test'

import { addressOf, on } from './kernel-page.ts'
import { expect, hold, test } from './test.ts'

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

/** 各种状态在页头上的说法，取自声明处（keeper/kernel_object/state.py）。 */
const SAID = {
  idle: '空闲',
  busy: '执行中',
  starting: '启动中',
  restarting: '重启中',
  stopping: '回收中',
  failed: '没能启动',
  dead: '进程已退出',
}

/** 0 到 count-1 各打一行，像 for i in range(count): print(prefix, i)。 */
const printed = (count: number, line: (i: number) => string = String) =>
  Array.from({ length: count }, (_, i) => `${line(i)}\n`).join('')

test('从列表点进来看一台；子 kernel 的号里有斜杠，地址与面包屑都认得', async ({ page, keeper }) => {
  const team = keeper.kernel('主刀').id
  const child = keeper.kernel('跑测试', {}, team)
  child.run("print('孩子')", '孩子\n')

  await page.goto('/#/kernels')
  await page.getByRole('link', { name: `${child.id} 跑测试` }).click()
  await expect(page).toHaveURL(new RegExp(`#/kernels/${encodeURIComponent(child.id)}$`))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(child.id)
  await expect(page.locator('[data-header]')).toContainText('跑测试')
  // 标签页与列表里同一个写法：开着几台时靠描述认。
  await expect(page).toHaveTitle(`${child.id} 跑测试 · loommux`)
  await expect(on(page).original).toContainText('孩子')
  await on(page).rows.first().click()
  await expect(page).toHaveURL(new RegExp(`${encodeURIComponent(child.id)}\\?cell=1$`))

  await page.getByRole('navigation', { name: '所在位置' }).getByRole('link').click()
  await expect(page).toHaveURL(/#\/kernels$/)
  await expect(page).toHaveTitle('Kernel · loommux')
})

test('手机宽度、最大的字号：每一种状态下号都看得全，下一步与状态栏的两格也看得全', async ({
  page,
  keeper,
  world,
}) => {
  // 号照守护者发：第 21 台的第十二个孩子，21/12。
  const team = Array.from({ length: 21 }, (_, n) => keeper.kernel(`第 ${n} 台`)).at(-1)!.id
  const kernel = Array.from({ length: 12 }, (_, n) => keeper.kernel(`分身 ${n}`, {}, team)).at(-1)!
  for (let n = keeper.kernels.size; n < 99; n += 1) keeper.kernel(`第 ${n} 台`).begin('等着')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(() => {
    localStorage.setItem(
      'loommux:settings',
      '{"theme":"system","fontSize":20,"measure":33,"lineHeight":1.7,"motion":"full"}',
    )
  })
  // 按住这一台的描述：放开以前它还没有状态，页头写着“正在连接”。
  const gate = hold()
  await page.route('**/object/descriptor?*', async (route) => {
    const asked = [...new URL(route.request().url()).searchParams.values()]
    if (asked.includes(kernel.id)) await gate.opened
    await route.fallback()
  })
  await page.goto(addressOf(kernel.id))
  const { run, said } = on(page)
  const header = page.locator('[data-header]')
  const heading = page.getByRole('heading', { level: 1 })
  /** 字被截掉多少像素。 */
  const cut = (at: Locator) => at.evaluate((node) => node.scrollWidth - node.clientWidth)
  await expect(header).toContainText('正在连接')
  await expect(heading).toHaveText(kernel.id)
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe(
    '20px',
  )
  expect(await cut(heading), '正在连接').toBe(0)
  gate.release()
  await expect(run).not.toHaveAttribute('aria-disabled')
  await expect(page.getByRole('button', { name: '中断' })).toBeInViewport({ ratio: 1 })
  const gone = 'kernel 的进程已经退出：restart 或 recycle'
  for (const status of [
    'idle',
    'busy',
    'starting',
    'restarting',
    'stopping',
    'failed',
    'dead',
  ] as const) {
    const refuses = status === 'dead' || status === 'failed'
    kernel.stage.set({ status }, { unavailable: refuses ? { submit: gone, look: gone } : {} })
    await expect(header).toContainText(SAID[status])
    await expect(heading).toHaveText(kernel.id)
    expect(await cut(heading), status).toBe(0)
    await expect(page.getByRole('button', { name: '更多' })).toBeInViewport({ ratio: 1 })
  }
  await expect(said).toHaveText('先在“更多”里重启')
  expect(await cut(said)).toBe(0)

  const bar = page.getByRole('contentinfo', { name: '状态栏' })
  const count = bar.getByRole('link')
  await expect(count).toContainText('99 台，')
  world.end()
  await expect(bar).toContainText('断了，正在重连')
  for (const item of [bar.getByText('断了，正在重连'), count])
    await expect(item).toBeInViewport({ ratio: 1 })
})

test('不能运行时说的是页面上的下一步，不是 Agent 手里的工具名；看一眼没看完照守护者的原话', async ({
  page,
  keeper,
}) => {
  const kernel = keeper.kernel('退出了')
  kernel.begin('import time; time.sleep(600)')
  await page.goto(addressOf(kernel.id))
  const { editor, glance, said } = on(page)
  await expect(said).toHaveText('跑完这一格才能运行下一格')
  await editor.fill('1 + 1')
  const looking = '正在看 look-1，等它看完再看'
  kernel.stage.set({}, { unavailable: { submit: '这一格还没跑完', look: looking } })
  await expect(glance).toHaveAttribute('aria-disabled', 'true')
  // 按不了的用 aria-disabled，按下去说得出为什么；Playwright 要 force 才肯按。
  await glance.click({ force: true })
  await expect(said).toHaveText(looking)

  const gone = 'kernel 的进程已经退出：restart 或 recycle'
  kernel.stage.set({ status: 'dead' }, { unavailable: { submit: gone, look: gone } })
  await expect(said).toHaveText('先在“更多”里重启')
  await editor.press('Control+Enter')
  await expect(said).toHaveClass(/text-destructive-foreground/)
  await expect(said).toHaveText('先在“更多”里重启')
  await expect(editor).toContainText('1 + 1')
})

test('长短不同的格子之间换：框一像素不动，整页不滚，每一格都从头读', async ({ page, keeper }) => {
  const kernel = keeper.kernel('长短')
  kernel.run('x = 1')
  kernel.run('for i in range(3000): print(i)', printed(3000))
  const long = Array.from({ length: 200 }, (_, n) => `a${n} = ${n}`).join('\n')
  kernel.run(`${long}\nfor i in range(500): print(i)`, printed(500))
  await page.goto(addressOf(kernel.id))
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
  keeper,
}) => {
  const kernel = keeper.kernel('很多格')
  for (let number = 1; number <= 30; number += 1) kernel.run(`第几格 = ${number}`)
  await page.goto(addressOf(kernel.id))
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
  kernel.run('第几格 = 31')
  await expect(current).toContainText('第几格 = 31')
  await expect.poll(clear).toBe(true)
})

test('输出在长：框不动，跟着最新的往下走，跑完以后仍在原处', async ({ page, keeper }) => {
  const kernel = keeper.kernel('在长')
  kernel.begin("print('开头')\nfor i in range(400): print('行', i)", '开头\n')
  await page.goto(addressOf(kernel.id))
  const { original, cell, rows } = on(page)
  await expect(original).toContainText('开头')
  await expect(rows).toHaveCount(1)
  const before = await frames(page)
  // 一段一段地长，像 kernel 一次次交来的输出。
  for (let from = 0; from < 400; from += 100) kernel.write(printed(100, (i) => `行 ${from + i}`))
  kernel.end()
  await expect(cell(1)).toContainText('成功')
  await expect(original).toContainText('行 399')
  expect(await frames(page)).toEqual(before)
  await expect
    .poll(() => original.evaluate((node) => node.scrollHeight - node.clientHeight - node.scrollTop))
    .toBeLessThan(2)
})

test('很长的输出：颜色跨行延续，空行复制得到', async ({ page, keeper }) => {
  const kernel = keeper.kernel('颜色')
  // 第一行打开红色，一直没有关：翻到末尾，没画过的那些行上的颜色也要算在内。
  kernel.run(
    `print('\\x1b[31m开头'); print('行\\n' * 3000); print('末尾')`,
    `\x1b[31m开头\n${'行\n'.repeat(3000)}\n末尾\n`,
  )
  await page.goto(addressOf(kernel.id))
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
  keeper,
}) => {
  const kernel = keeper.kernel('停着')
  kernel.run("print('甲')", '甲\n')
  kernel.run("print('乙')", '乙\n')
  await page.goto(addressOf(kernel.id))
  const { rows, current, original, cell } = on(page)
  await expect(original).toContainText('乙')
  await rows.first().click()
  await expect(original).toContainText('甲')
  const before = await frames(page)

  kernel.run("print('丙')", '丙\n')
  await expect(rows).toHaveCount(3)
  await expect(current).toContainText("print('甲')")
  await expect(original).toContainText('甲')
  expect(await frames(page)).toEqual(before)
  await page.getByRole('button', { name: '最新 · 又来了 1 格' }).click()
  await expect(cell(3)).toContainText('丙')
  await expect(page).toHaveURL(new RegExp(`#/kernels/${kernel.id}$`))
  // 接着跟：再来一格就跟过去。
  kernel.run("print('丁')", '丁\n')
  await expect(cell(4)).toContainText('丁')
  await expect(current).toContainText("print('丁')")
})

test('复制输出：看着哪一种就复制哪一种的全部；代码也能整份复制', async ({
  page,
  keeper,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const kernel = keeper.kernel('复制')
  const source = "print('\\x1b[32m绿\\x1b[0m\\n'); [print(i, 'y' * 50) for i in range(3000)];"
  kernel.run(source, `\x1b[32m绿\x1b[0m\n\n${printed(3000, (i) => `${i} ${'y'.repeat(50)}`)}`)
  // 守护者交回的那一页怎样写由它自己的测试证明；这里只要一页省略过的，看复制的是不是它的全部。
  const read = `Out[1] · 0.4 s:\n绿\n\n0 ${'y'.repeat(50)}\n…（输出已省略，共 3002 行）\n`
  kernel.page(1, { blocks: [{ text: read }], omitted: true })
  kernel.run('x = 1')
  await page.goto(addressOf(kernel.id, '?cell=1'))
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
  keeper,
}) => {
  const kernel = keeper.kernel('从头数')
  await page.goto(addressOf(kernel.id, '?cell=2'))
  const { cell, rows } = on(page)
  await expect(page.getByText('这一生没有第 2 格')).toBeVisible()
  for (const number of [1, 2, 3]) kernel.run(`print('第', ${number})`, `第 ${number}\n`)
  await expect(rows).toHaveCount(3)
  await expect(cell(2)).toContainText('第 2')
  await expect(page.getByRole('button', { name: '最新 · 又来了 3 格' })).toBeVisible()
})

test('监视各一行，右边是它的输出；登记它的那一格点得过去', async ({ page, keeper }) => {
  const kernel = keeper.kernel('监视')
  kernel.run("watches.start('train', train(), background=True, done_within=20);")
  kernel.watch('train', {
    status: 'running',
    output: ['第一轮\n'],
    ticket: 'cell-1',
    belongs: 'cell-1',
  })
  kernel.run('x = 1')
  await page.goto(addressOf(kernel.id))
  await page.getByRole('button', { name: '监视 1' }).click()
  const { original, cell } = on(page)
  const watch = page.getByRole('region', { name: '监视 train' })
  await expect(original).toContainText('第一轮')
  await expect(watch).toContainText('运行中')
  kernel.watch('train', {
    status: 'ok',
    output: ['第一轮\n', '收工\n'],
    started: '2026-12-23T11:01:07.500Z',
    finished: '2026-12-23T12:33:15.800Z',
    asleep: 5401.6,
  })
  await expect(original).toContainText('收工')
  await expect(watch).toContainText('成功')
  // 睡着的 90 分钟不是活。
  await expect(watch).toContainText('126.7 s')
  await watch.getByRole('link', { name: 'In [1] 登记' }).click()
  await expect(cell(1)).toContainText('watches.start')
})

test('“更多”顶上写着这台的工作目录、进程号、第几次拉起与版本；工作目录写全，拖着选得中', async ({
  page,
  keeper,
}) => {
  const kernel = keeper.kernel('细节')
  kernel.stage.set({ cwd: '/home/t103o/workbench/projects/loommux/tmp/一个很深的工作目录' })
  await page.goto(addressOf(kernel.id))
  await page.getByRole('button', { name: '更多' }).click()
  const about = page.getByRole('group', { name: '这台 Kernel' })
  const now = kernel.state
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

test('放不下列表时按回车一路换到头：焦点一直在按下的那一个上，“最新”也不挪', async ({
  page,
  keeper,
}) => {
  const kernel = keeper.kernel('窄屏键盘')
  for (const name of ['甲', '乙', '丙']) kernel.run(`print('${name}')`, `${name}\n`)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(addressOf(kernel.id))
  const { cell } = on(page)
  const previous = page.getByRole('link', { name: '前一格' })
  const latest = page.getByRole('button', { name: /最新/ })
  await expect(cell(3)).toBeVisible()
  // 靠右摆着：字长了往左伸，右边与上下不动。
  const place = async () => {
    const { x, y, width } = (await latest.boundingBox())!
    return [Math.round(x + width), y]
  }
  const before = await place()
  await previous.focus()
  for (const number of [2, 1]) {
    await page.keyboard.press('Enter')
    await expect(cell(number)).toBeVisible()
    await expect(previous).toBeFocused()
  }
  await expect(previous).toBeDisabled()
  await page.keyboard.press('Enter')
  await expect(cell(1)).toBeVisible()
  await expect(previous).toBeFocused()
  expect(await place()).toEqual(before)
  // 看一眼只有最近一次，没有前后。
  await page.getByRole('button', { name: '看一眼' }).first().click()
  await expect(previous).toHaveCount(0)
  expect(await place()).toEqual(before)
})

for (const [width, height] of [
  [900, 800],
  [390, 844],
] as const)
  test(`${width} 宽放不下列表：前后按钮换格，写一格仍在最下面，横向不溢出`, async ({
    page,
    keeper,
  }) => {
    const kernel = keeper.kernel('窄')
    kernel.run("print('甲')", '甲\n')
    kernel.run(
      "for i in range(300): print('乙', i)",
      printed(300, (i) => `乙 ${i}`),
    )
    await page.setViewportSize({ width, height })
    await page.goto(addressOf(kernel.id))
    const { cell, form } = on(page)
    await expect(cell(2)).toContainText('300 行')
    // 代码与输出上下排，两块一起放得下，不用再滚一层。
    expect(await cell(2).evaluate((node) => node.scrollHeight - node.clientHeight)).toBe(0)
    const before = await form.boundingBox()
    expect(before!.y + before!.height).toBeLessThanOrEqual(height)
    await page.getByRole('link', { name: '前一格' }).click()
    await expect(cell(1)).toContainText('甲')
    expect(await form.boundingBox()).toEqual(before)
    await expect(page.getByRole('link', { name: '前一格' })).toBeDisabled()
    await page.getByRole('link', { name: '后一格' }).click()
    await expect(cell(2)).toBeVisible()
    expect(
      await page.evaluate(() => {
        const main = document.querySelector('main')!
        return main.scrollWidth - main.clientWidth
      }),
    ).toBe(0)
    await expect(page.getByRole('button', { name: '更多' })).toBeInViewport({ ratio: 1 })
  })
