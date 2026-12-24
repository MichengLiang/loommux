/// <reference lib="dom" />
/*
 * Kernel 列表、清理闲置、新建，设置里的自动回收与关于，状态栏（docs/explanation/pages.rst 的“Kernel 列表”）。守护者交出的对象由
 * 每条用例的世界给（e2e/test.ts 的 keeper）；收不收、连同谁一起收要真守护者才证明得了，在 e2e-daemon/kernels.spec.ts。
 */
import type { Page } from '@playwright/test'

import type { World } from '../hypermorph/world/index.js'

import { ago } from './keeper.ts'
import { on } from './kernel-page.ts'
import { lineOf, openTidy, rowOf } from './locate.ts'
import { expect, test } from './test.ts'

/** 列表此刻从上到下是哪几台。 */
const order = (page: Page) =>
  page
    .getByRole('row')
    .getByRole('link')
    .evaluateAll((links) => links.map((link) => link.textContent.split(' ')[0]))

const overflow = (page: Page) =>
  page.evaluate(() => {
    const main = document.querySelector('main')!
    return main.scrollWidth - main.clientWidth
  })

/** 页面向看板问过的条件（board.select 的参数），从 from 那一次起。 */
const askedSince = (world: World, from: number) =>
  world.calls.slice(from).flatMap(({ name, values }) => (name === 'select' ? [values] : []))

test('一行一台：按组排、按层缩进；点一行的任何地方进去；换一种排法写在地址里，回来还在', async ({
  page,
  keeper,
}) => {
  // 在场按一家算（守护者的投影，tests/keeper/housekeeping/test_board.py）：主刀一家刚刚有人声明过在场，孩子跟着父 kernel。
  const seen = { last_seen: ago(1_000) }
  const team = keeper.kernel('主刀', seen).id
  const other = keeper.kernel('另一台', { memory_mib: 120 }).id
  const helper = keeper.kernel('跑测试', seen, team).id
  await page.goto('/#/kernels')
  await expect(rowOf(page, other)).toBeVisible()
  expect(await order(page)).toEqual([team, helper, other])
  const left = async (id: string) =>
    (await rowOf(page, id).getByRole('link').boundingBox())?.x ?? Number.NaN
  expect(await left(helper)).toBeGreaterThan(await left(team))
  expect(await left(other)).toBe(await left(team))
  await expect(rowOf(page, helper)).toContainText('刚刚还在')
  await expect(rowOf(page, other).getByRole('cell').nth(4)).toHaveText('没有')
  await expect(rowOf(page, other)).toContainText(/\d+ MiB/)

  // 最久没动的在上：新建的先后是 team、other、helper；再点反过来。
  const head = page.getByRole('columnheader', { name: '最后操作' })
  await head.getByRole('button').click()
  await expect(head).toHaveAttribute('aria-sort', 'ascending')
  expect(await order(page)).toEqual([team, other, helper])
  // 换了排法，上一行不再是父 kernel，就不缩进。
  expect(await left(helper)).toBe(await left(team))
  await head.getByRole('button').click()
  await expect(head).toHaveAttribute('aria-sort', 'descending')
  expect(await order(page)).toEqual([helper, other, team])

  await rowOf(page, other).getByRole('cell').nth(2).click()
  await expect(page).toHaveURL(new RegExp(`#/kernels/${other}$`))
  await page.goBack()
  await expect(page).toHaveURL(/\?sort=touched\.desc$/)
  expect(await order(page)).toEqual([helper, other, team])
  await page
    .getByRole('columnheader', { name: 'Kernel' })
    .getByRole('button', { name: 'Kernel' })
    .click()
  expect(await order(page)).toEqual([team, helper, other])
})

test('搜索：写号得到它整组，写描述按子串；一台都没有时说在找什么，能清掉', async ({
  page,
  keeper,
}) => {
  const team = keeper.kernel('Zebra').id
  const helper = keeper.kernel('跑测试', {}, team).id
  const other = keeper.kernel(`第 ${team} 次量时间`).id
  await page.goto('/#/kernels')
  await expect(rowOf(page, other)).toBeVisible()
  const search = page.getByRole('searchbox')
  await search.fill('zeb')
  await expect(rowOf(page, other)).toHaveCount(0)
  expect(await order(page)).toEqual([team])
  await search.fill(helper)
  await expect(rowOf(page, helper)).toBeVisible()
  expect(await order(page)).toEqual([helper])
  await search.fill('没有的')
  await expect(page.getByText('没有号或描述里带“没有的”的 Kernel')).toBeVisible()
  await page.reload()
  await expect(search).toHaveValue('没有的')
  await page.getByRole('button', { name: '清除搜索' }).click()
  await expect(rowOf(page, other)).toBeVisible()
  expect(await order(page)).toEqual([team, helper, other])
})

test('窄屏：其余几样写在描述下面，横向不溢出', async ({ page, keeper }) => {
  const { id } = keeper.kernel('一句写得很长很长的描述，说清楚这一台此后在做什么，长到一行放不下', {
    memory_mib: 87,
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/kernels')
  await expect(rowOf(page, id).getByText(/^刚刚 · 没有会话 · \d+ MiB$/)).toBeVisible()
  await expect(page.getByRole('columnheader')).toHaveText(['', 'Kernel', '状态'])
  expect(await overflow(page)).toBe(0)
  for (const name of ['清理闲置', '新建'])
    await expect(page.getByRole('button', { name })).toBeInViewport({ ratio: 1 })
})

test('清理闲置问的是两组：没有会话的只看最后操作，没写最后操作就不问它；两个时间都空着谁也不问', async ({
  page,
  keeper,
  world,
}) => {
  const seen = keeper.kernel('有过会话', { last_seen: ago(1_000) }).id
  const alone = keeper.kernel('没有会话').id
  const { dialog, idle, away, recycle } = await openTidy(page)
  await expect(lineOf(page, seen)).toContainText('会话刚刚还在')
  await expect(lineOf(page, alone)).toContainText('没有会话')
  expect(askedSince(world, 0)).toEqual([
    { group: 'declared', condition: { idle_minutes: 30, away_minutes: 30, running: 'exclude' } },
    {
      group: 'undeclared',
      condition: { idle_minutes: 30, away_minutes: null, running: 'exclude' },
    },
  ])
  // 对话框打开时在放大，停下来再量。
  await dialog.evaluate((node) => Promise.all(node.getAnimations().map((each) => each.finished)))
  const before = await recycle.boundingBox()

  let from = world.calls.length
  await idle.fill('')
  await expect(lineOf(page, alone)).toHaveCount(0)
  await expect(lineOf(page, seen)).toBeVisible()
  expect(askedSince(world, from)).toEqual([
    { group: 'declared', condition: { idle_minutes: null, away_minutes: 30, running: 'exclude' } },
  ])

  from = world.calls.length
  await away.fill('')
  await expect(dialog).toContainText('至少写一个时间')
  await expect(recycle).toBeDisabled()
  expect(askedSince(world, from)).toEqual([])
  // 名单长短变了，按钮还在原处。
  expect(await recycle.boundingBox()).toEqual(before)
})

test('清理闲置在手机上放得下；正在执行的写着正在执行', async ({ page, keeper }) => {
  const busy = keeper.kernel('忙着')
  busy.begin('import time; time.sleep(600)')
  await page.setViewportSize({ width: 375, height: 667 })
  const { dialog } = await openTidy(page)
  await dialog.getByRole('button', { name: '也收' }).click()
  await expect(lineOf(page, busy.id)).toContainText('正在执行')
  await dialog.evaluate((node) => Promise.all(node.getAnimations().map((each) => each.finished)))
  const { y, height } = (await dialog.boundingBox())!
  expect(y).toBeGreaterThanOrEqual(0)
  expect(y + height).toBeLessThanOrEqual(667)
  await dialog.getByRole('button', { name: '取消' }).scrollIntoViewIfNeeded()
  await expect(dialog.getByRole('button', { name: '取消' })).toBeInViewport({ ratio: 1 })
})

test('收掉的是最后一台：表空了，收了哪一台还写在那里', async ({ page, keeper }) => {
  const last = keeper.kernel('最后一台').id
  const { dialog, recycle } = await openTidy(page)
  await recycle.click()
  await expect(dialog.getByRole('status')).toHaveText('回收了 1 台')
  await expect(page.getByText('还没有 Kernel')).toBeAttached()
  await expect(lineOf(page, last)).toContainText('最后一台')
  await expect(lineOf(page, last)).toContainText('已回收')
})

test('新建：描述必须写；放进一组，建好就到它那一页，接着就能写；刷新以后焦点不抢', async ({
  page,
  keeper,
}) => {
  const team = keeper.kernel('主刀').id
  await page.goto('/#/kernels')
  await page.getByRole('button', { name: '新建' }).click()
  const dialog = page.getByRole('dialog', { name: '新建 Kernel' })
  await dialog.getByRole('button', { name: '新建' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('必须填写')
  await dialog.getByRole('textbox', { name: '描述' }).fill('   ')
  await expect(dialog.getByRole('alert')).toHaveText('必须填写')
  await dialog.getByRole('textbox', { name: '描述' }).fill('先写错目录')
  await dialog.getByRole('textbox', { name: '工作目录' }).fill('/没有这里')
  keeper.refusesCreate = '工作目录 /没有这里 不存在'
  await dialog.getByRole('button', { name: '新建' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('工作目录 /没有这里 不存在')
  keeper.refusesCreate = null
  await dialog.getByRole('textbox', { name: '工作目录' }).fill('')
  await dialog.getByRole('textbox', { name: '描述' }).fill('跑测试')
  await dialog.getByRole('combobox', { name: '放进哪一组' }).click()
  await page.getByRole('option', { name: `${team} 主刀` }).click()
  await dialog.getByRole('button', { name: '新建' }).click()
  await expect(page).toHaveURL(/#\/kernels\/1%2F1$/)
  await expect(page.locator('[data-header]')).toContainText('跑测试')
  await expect(dialog).toHaveCount(0)
  const { editor } = on(page)
  await expect(editor).toBeFocused()
  await page.reload()
  await expect(editor).toBeVisible()
  await expect(editor).not.toBeFocused()
})

test('自动回收：写上时间就存给守护者，刷新还在；清空就是关；没有存下时翻回来，说出为什么', async ({
  page,
  keeper,
}) => {
  const policy = () => keeper.daemon.state.recycle_when
  await page.goto('/#/settings?section=recycling')
  const group = page.locator('#recycling')
  const idle = group.getByRole('textbox', { name: '没有会话的：最后操作超过' })
  const only = group.getByRole('group', { name: '没有会话的：在跑的' }).getByLabel('只收')
  await expect(idle).toBeVisible()
  // 时间还没写：先记着在跑的怎样对待，守护者那里什么也没有。
  await only.check()
  await idle.fill('60')
  await idle.press('Enter')
  await expect(group).toContainText('最后操作超过 60 分钟，就回收；只收在跑的')
  await expect
    .poll(policy)
    .toEqual({ undeclared: { idle_minutes: 60, away_minutes: null, running: 'only' } })
  const away = group.getByRole('textbox', { name: '有过会话的：会话断开超过' })
  await away.fill('30')
  await away.press('Enter')
  await expect.poll(() => Object.keys(policy()).length).toBe(2)
  await page.reload()
  await expect(idle).toHaveValue('60')
  await expect(only).toBeChecked()
  await expect(away).toHaveValue('30')

  await page.route('**/commands', (route) => route.abort())
  await idle.fill('5')
  await idle.press('Enter')
  await expect(group.getByRole('alert')).toContainText('没有收到命令的回答')
  await expect(idle).toHaveValue('60')
  await page.unroute('**/commands')
  await idle.fill('')
  await idle.press('Enter')
  await expect.poll(() => Object.keys(policy())).toEqual(['declared'])
  await expect(idle).toHaveValue('')
})

test('关于：解释器、代码、开机文件与地址照守护者说的写', async ({ page, keeper }) => {
  keeper.daemon.set({ url: 'http://127.0.0.1:8811' })
  await page.goto('/#/settings?section=about')
  const about = page.locator('#about')
  await expect(about).toContainText(keeper.daemon.state.python)
  await expect(about).toContainText('0.13.1 · 2e3d90e')
  await expect(about).toContainText('没有')
  await expect(about).toContainText('http://127.0.0.1:8811')
})

test('状态栏：哪一页都写着几台在跑、还有多少内存；守护者停了就说断了', async ({
  page,
  keeper,
  world,
}) => {
  const busy = keeper.kernel('忙着')
  const idle = keeper.kernel('闲着')
  keeper.machine({ available_mib: 9_216, total_mib: 15_974, cpu_percent: 3.5 })
  await page.goto('/#/settings')
  const bar = page.getByRole('contentinfo', { name: '状态栏' })
  await expect(bar).toContainText('已连接')
  await expect(bar).toContainText('2 台，0 台在跑')
  await expect(bar).toContainText('内存还有 9.0 GiB，共 15.6 GiB')
  const places = () =>
    bar
      .locator('a, span:has(> svg)')
      .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().x))
  const before = await places()
  busy.begin('import time; time.sleep(600)')
  await expect(bar).toContainText('2 台，1 台在跑')
  // “在跑”照看板的判法，与清理闲置里的是同一个词：前台空着、监视还在跑的也算。
  idle.watch('train', { status: 'running' })
  await expect(bar).toContainText('2 台，2 台在跑')
  await bar.getByRole('link').click()
  await expect(page).toHaveURL(/#\/kernels$/)
  await expect(rowOf(page, busy.id)).toContainText('执行中')

  world.end()
  await expect(bar).toContainText('断了，正在重连')
  expect(await places()).toEqual(before)
})
