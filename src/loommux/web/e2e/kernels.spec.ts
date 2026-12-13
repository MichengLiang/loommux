/// <reference lib="dom" />
/*
 * Kernel 列表、清理闲置、新建，设置里的自动回收与关于，状态栏（docs/explanation/pages.rst 的“Kernel 列表”）。每条测试有
 * 自己的守护进程（e2e/fixtures.ts）。
 */
import type { APIRequestContext, Page } from '@playwright/test'

import { kernel, state } from './api.ts'
import { expect, test } from './fixtures.ts'
import { lineOf, rowOf } from './locate.ts'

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

const policy = async (request: APIRequestContext) => (await state(request, 'daemon')).recycle_when

/**
 * 记下页面问了看板什么，再去掉时间转给守护者：条件最少写 1 分钟，而测试里的 kernel 都是刚建的。哪些合条件由守护者判，
 * 有它自己的测试；这里看的是页面问得对不对、拿到名单以后怎样做。
 */
async function askWithoutTime(page: Page) {
  const asked: { group: string; condition: Record<string, unknown> }[] = []
  await page.route('**/commands', async (route) => {
    const body = route.request().postDataJSON() as { name: string; values: (typeof asked)[number] }
    if (body.name !== 'select') return route.continue()
    asked.push(body.values)
    const condition = { ...body.values.condition, idle_minutes: null, away_minutes: null }
    return route.continue({
      postData: JSON.stringify({ ...body, values: { ...body.values, condition } }),
    })
  })
  return asked
}

const beat = async (request: APIRequestContext, id: string) =>
  expect(
    (await request.post('/objects/presence/commands/heartbeat', { data: { kernel: id } })).ok(),
  ).toBe(true)

const openTidy = async (page: Page) => {
  await page.goto('/#/kernels')
  await page.getByRole('button', { name: '清理闲置' }).click()
  const dialog = page.getByRole('dialog', { name: '清理闲置' })
  return {
    dialog,
    idle: dialog.getByRole('textbox', { name: '最后操作超过' }),
    away: dialog.getByRole('textbox', { name: '会话断开超过' }),
    recycle: dialog.getByRole('button', { name: /^回收/ }),
  }
}

test('一行一台：按组排、按层缩进；点一行的任何地方进去；换一种排法写在地址里，回来还在', async ({
  page,
  request,
}) => {
  const team = await kernel(request, '主刀')
  const other = await kernel(request, '另一台')
  const helper = await kernel(request, '跑测试', team)
  await beat(request, team)
  await page.goto('/#/kernels')
  await expect(rowOf(page, other)).toBeVisible()
  expect(await order(page)).toEqual([team, helper, other])
  const left = async (id: string) =>
    (await rowOf(page, id).getByRole('link').boundingBox())?.x ?? Number.NaN
  expect(await left(helper)).toBeGreaterThan(await left(team))
  expect(await left(other)).toBe(await left(team))
  // 在场按一家算：孩子跟着父 kernel。
  await expect(rowOf(page, helper)).toContainText('刚刚还在')
  await expect(rowOf(page, other).getByRole('cell').nth(4)).toHaveText('没有')
  await expect(rowOf(page, other)).toContainText(/\d+ MiB/, { timeout: 20_000 })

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
  request,
}) => {
  const team = await kernel(request, 'Zebra')
  const helper = await kernel(request, '跑测试', team)
  const other = await kernel(request, `第 ${team} 次量时间`)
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

test('窄屏：其余几样写在描述下面，横向不溢出', async ({ page, request }) => {
  const id = await kernel(
    request,
    '一句写得很长很长的描述，说清楚这一台此后在做什么，长到一行放不下',
  )
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/kernels')
  await expect(rowOf(page, id).getByText(/^刚刚 · 没有会话 · \d+ MiB$/)).toBeVisible({
    timeout: 20_000,
  })
  await expect(page.getByRole('columnheader')).toHaveText(['', 'Kernel', '状态'])
  expect(await overflow(page)).toBe(0)
  for (const name of ['清理闲置', '新建'])
    await expect(page.getByRole('button', { name })).toBeInViewport({ ratio: 1 })
})

test('清理闲置问的是两组：没有会话的只看最后操作，没写最后操作就不问它；两个时间都空着谁也不问', async ({
  page,
  request,
}) => {
  const seen = await kernel(request, '有过会话')
  const alone = await kernel(request, '没有会话')
  await beat(request, seen)
  const asked = await askWithoutTime(page)
  const { dialog, idle, away, recycle } = await openTidy(page)
  await expect(lineOf(page, seen)).toContainText('会话刚刚还在')
  await expect(lineOf(page, alone)).toContainText('没有会话')
  expect(asked).toEqual([
    { group: 'declared', condition: { idle_minutes: 30, away_minutes: 30, running: 'exclude' } },
    {
      group: 'undeclared',
      condition: { idle_minutes: 30, away_minutes: null, running: 'exclude' },
    },
  ])
  // 对话框打开时在放大，停下来再量。
  await dialog.evaluate((node) => Promise.all(node.getAnimations().map((each) => each.finished)))
  const before = await recycle.boundingBox()

  asked.length = 0
  await idle.fill('')
  await expect(lineOf(page, alone)).toHaveCount(0)
  await expect(lineOf(page, seen)).toBeVisible()
  expect(asked).toEqual([
    { group: 'declared', condition: { idle_minutes: null, away_minutes: 30, running: 'exclude' } },
  ])

  asked.length = 0
  await away.fill('')
  await expect(dialog).toContainText('至少写一个时间')
  await expect(recycle).toBeDisabled()
  expect(asked).toEqual([])
  // 名单长短变了，按钮还在原处。
  expect(await recycle.boundingBox()).toEqual(before)
})

test('清理闲置：勾着的才收，孩子随父 kernel；看到以后有人用过的不收，说出来', async ({
  page,
  request,
}) => {
  const team = await kernel(request, '主刀')
  const helper = await kernel(request, '跑测试', team)
  const used = await kernel(request, '又有人用')
  const kept = await kernel(request, '留着')
  await askWithoutTime(page)
  const { dialog, recycle } = await openTidy(page)
  await expect(recycle).toHaveText('回收 4 台')
  await expect(lineOf(page, team)).toContainText(`连同 ${helper}`)
  await expect(lineOf(page, helper)).toContainText(`随 ${team} 一起回收`)
  await expect(lineOf(page, helper).getByRole('checkbox')).toBeDisabled()
  // 不收父 kernel 时，孩子可以单独收。
  await lineOf(page, team).getByRole('checkbox').click()
  await expect(recycle).toHaveText('回收 3 台')
  await expect(lineOf(page, helper).getByRole('checkbox')).toBeEnabled()
  await lineOf(page, team).getByRole('checkbox').click()
  await lineOf(page, kept).getByRole('checkbox').click()
  await expect(recycle).toHaveText('回收 3 台')

  expect(
    (await request.post(`/objects/${used}/commands/look`, { data: { source: '1' } })).ok(),
  ).toBe(true)
  await recycle.click()
  await expect(dialog.getByRole('status')).toHaveText('回收了 2 台，1 台没有收', {
    timeout: 20_000,
  })
  await expect(lineOf(page, helper)).toContainText('已回收')
  await expect(lineOf(page, used)).toContainText('在你看到以后又被操作过')
  await dialog.getByRole('button', { name: '关闭' }).click()
  await expect(rowOf(page, team)).toHaveCount(0)
  await expect(rowOf(page, helper)).toHaveCount(0)
  await expect(rowOf(page, used)).toBeVisible()
  await expect(rowOf(page, kept)).toBeVisible()
})

test('清理闲置在手机上放得下；正在执行的写着正在执行', async ({ page, request }) => {
  const id = await kernel(request, '忙着')
  await request.post(`/objects/${id}/commands/submit`, {
    data: { source: 'import time; time.sleep(600)' },
  })
  await askWithoutTime(page)
  await page.setViewportSize({ width: 375, height: 667 })
  const { dialog } = await openTidy(page)
  await dialog.getByRole('button', { name: '也收' }).click()
  await expect(lineOf(page, id)).toContainText('正在执行')
  await dialog.evaluate((node) => Promise.all(node.getAnimations().map((each) => each.finished)))
  const { y, height } = (await dialog.boundingBox())!
  expect(y).toBeGreaterThanOrEqual(0)
  expect(y + height).toBeLessThanOrEqual(667)
  await dialog.getByRole('button', { name: '取消' }).scrollIntoViewIfNeeded()
  await expect(dialog.getByRole('button', { name: '取消' })).toBeInViewport({ ratio: 1 })
})

test('收掉的是最后一台：表空了，收了哪一台还写在那里', async ({ page, request }) => {
  const last = await kernel(request, '最后一台')
  await askWithoutTime(page)
  const { dialog, recycle } = await openTidy(page)
  await recycle.click()
  await expect(dialog.getByRole('status')).toHaveText('回收了 1 台', { timeout: 20_000 })
  await expect(page.getByText('还没有 Kernel')).toBeAttached({ timeout: 20_000 })
  await expect(lineOf(page, last)).toContainText('最后一台')
  await expect(lineOf(page, last)).toContainText('已回收')
})

test('新建：描述必须写；放进一组，建好就到它那一页', async ({ page, request }) => {
  const team = await kernel(request, '主刀')
  await page.goto('/#/kernels')
  await page.getByRole('button', { name: '新建' }).click()
  const dialog = page.getByRole('dialog', { name: '新建 Kernel' })
  await dialog.getByRole('button', { name: '新建' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('必须填写')
  await dialog.getByRole('textbox', { name: '描述' }).fill('   ')
  await expect(dialog.getByRole('alert')).toHaveText('必须填写')
  await dialog.getByRole('textbox', { name: '描述' }).fill('先写错目录')
  await dialog.getByRole('textbox', { name: '工作目录' }).fill('/没有这里')
  await dialog.getByRole('button', { name: '新建' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('工作目录 /没有这里 不存在')
  await dialog.getByRole('textbox', { name: '工作目录' }).fill('')
  await dialog.getByRole('textbox', { name: '描述' }).fill('跑测试')
  await dialog.getByRole('combobox', { name: '放进哪一组' }).click()
  await page.getByRole('option', { name: `${team} 主刀` }).click()
  await dialog.getByRole('button', { name: '新建' }).click()
  await expect(page).toHaveURL(/#\/kernels\/1%2F1$/)
  await expect(page.locator('[data-header]')).toContainText('跑测试')
  await expect(dialog).toHaveCount(0)
})

test('自动回收：写上时间就存给守护者，刷新还在；清空就是关；没有存下时翻回来，说出为什么', async ({
  page,
  request,
}) => {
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
    .poll(() => policy(request))
    .toEqual({ undeclared: { idle_minutes: 60, away_minutes: null, running: 'only' } })
  const away = group.getByRole('textbox', { name: '有过会话的：会话断开超过' })
  await away.fill('30')
  await away.press('Enter')
  await expect.poll(async () => Object.keys(await policy(request)).length).toBe(2)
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
  await expect.poll(async () => Object.keys(await policy(request))).toEqual(['declared'])
  await expect(idle).toHaveValue('')
})

test('关于：解释器、开机文件与地址照守护者说的写', async ({ page, request, daemon }) => {
  await page.goto('/#/settings?section=about')
  const about = page.locator('#about')
  await expect(about).toContainText((await state(request, 'daemon')).python as string)
  await expect(about).toContainText('没有')
  await expect(about).toContainText(daemon.origin)
})

test('状态栏：哪一页都写着几台在执行、还有多少内存；守护者停了就说连接断了', async ({
  page,
  request,
  daemon,
}) => {
  const id = await kernel(request, '忙着')
  await kernel(request, '闲着')
  await page.goto('/#/settings')
  const bar = page.getByRole('contentinfo', { name: '状态栏' })
  await expect(bar).toContainText('已连接')
  await expect(bar).toContainText('2 台里 0 台在执行')
  await expect(bar).toContainText(/内存还有 [\d.]+ GiB，共 [\d.]+ GiB/, { timeout: 20_000 })
  const places = () =>
    bar
      .locator('a, span:has(> svg)')
      .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().x))
  const before = await places()
  const source = 'import time; time.sleep(600)'
  await request.post(`/objects/${id}/commands/submit`, { data: { source } })
  await expect(bar).toContainText('2 台里 1 台在执行')
  await bar.getByRole('link').click()
  await expect(page).toHaveURL(/#\/kernels$/)
  await expect(rowOf(page, id)).toContainText('执行中')

  await daemon.stop()
  await expect(bar).toContainText('连接断了，正在重连', { timeout: 20_000 })
  expect(await places()).toEqual(before)
})
