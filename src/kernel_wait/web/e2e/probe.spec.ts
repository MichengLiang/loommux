/*
 * 槽位上那个号属于哪一生（biz/probe.ts 的三态），以及它顺手写进缓存的那一格。
 *
 * 与 history.spec.ts 是同一件事的两面，共用 e2e/serve.ts 起的那台守护进程：那边管“什么时候取哪一格”，这边管“问的是
 * 哪一生、答回来以前说哪句话、答回来的那一格后来谁读到”。分开放是因为 history.spec.ts 已经贴着 .oxlintrc.json 的
 * max-lines 上限（400，跳过空行与注释），再加两条就红。
 */
import { expect, test, type APIRequestContext } from '@playwright/test'

const state = async (request: APIRequestContext, name: string) =>
  (await (await request.get(`/objects/${name}/snapshot`)).json()).state

/** 起一个 kernel，等它空闲。 */
async function kernel(request: APIRequestContext, name: string) {
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')
}

/** 交一格并等它跑完；格子号也等，别让下一格抢到前面。 */
async function submit(request: APIRequestContext, name: string, number: number, source: string) {
  const sent = await request.post(`/objects/${name}/commands/submit`, { data: { source } })
  expect(sent.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).cell.number, { timeout: 30_000 })
    .toBe(number)
  await expect
    .poll(async () => (await state(request, name)).cell.status, { timeout: 30_000 })
    .toBe('ok')
}

test('重启以后第一次翻开：探测还没答回来之前，说明行不报区间，只说正在认这个号属于哪一生', async ({
  page,
  request,
}) => {
  const name = 'verdict'
  await kernel(request, name)
  await submit(request, name, 1, "print('first')")
  await submit(request, name, 2, "print('second')")

  /*
    把探测按住：重启以后那一次 history(2, 2) 什么时候答回来由测试者说了算。这期间面板必须说“正在认”，
    不许先照着槽位上那个号把上一生的区间写出来——那正是这一项要消灭的那句话。放开以后才轮到“上一生的格子”。
  */
  let release = () => {}
  const released = new Promise<void>((resolve) => {
    release = resolve
  })
  let intercept = () => {}
  const held = new Promise<void>((resolve) => {
    intercept = resolve
  })
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as { name?: string }
    if (body.name === 'history') {
      intercept()
      await released
    }
    await route.continue()
  })

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  const restarted = await request.post(`/objects/${name}/commands/restart`, { data: {} })
  expect(restarted.ok()).toBe(true)
  await expect.poll(async () => (await state(request, name)).launch, { timeout: 30_000 }).toBe(2)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')
  // 卡片头部也写着第几次拉起：等它变成第 2 次，页面上这一份快照才是重启以后的。
  await expect(card).toContainText('第 2 次拉起', { timeout: 20_000 })

  await card.getByRole('button', { name: '历史' }).click()
  await held
  // 还没答回来：说明行只有“第 2 次拉起”，区间一个字都没有；索引说正在认这个号。
  await expect(card).toContainText('正在认这个号属于哪一生')
  await expect(card).not.toContainText('In[1]–')
  await expect(card.getByRole('button', { name: '第 2 格' })).toHaveCount(0)
  release()
  // 答回来以后：这个号这一生里没有，索引说槽位上还是上一生的格子，区间仍然不许出现。
  await expect(card).toContainText('槽位上还是上一生的格子', { timeout: 20_000 })
  await expect(card).not.toContainText('In[1]–')
})

test('探测顺手写进缓存的那一格：它成了从前的号以后点开，不再发 history', async ({
  page,
  request,
}) => {
  const name = 'thrift'
  await kernel(request, name)
  await submit(request, name, 1, "print('first')")

  const asked: Record<string, unknown>[] = []
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history') asked.push(body.values ?? {})
    await route.continue()
  })

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await card.getByRole('button', { name: '历史' }).click()
  // 探测问的就是槽位上这一格；答回来的一格顺手进缓存。当刻看不出收益：它就是 latest，点它只是回到此刻。
  await expect.poll(async () => asked.length).toBe(1)
  expect(asked).toEqual([{ first: 1, last: 1 }])

  // 槽位再往前走一格：latest 成了 2，第 1 格从此是可点的「从前的号」——缓存正是在这条路上被读到。
  await submit(request, name, 2, "print('second')")
  // 等这个新号也探过（此刻那一格属于这一生），索引才画得出来。
  await expect(card.getByRole('button', { name: '第 1 格' })).toBeVisible({ timeout: 20_000 })

  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  /*
    这一行钉着那次预取：点「从前的号」没有再发 history(1, 1)，省掉的正是那一次往返（本项目的实测量级是 69 字节，
    但该等的是同一个往返）。哪天有人把 probe 里 remember(slotNumber, entries[0]) 当成「没人读的写入」删掉，
    就会在这里看见代价：这一生会多出第三次请求。
  */
  expect(asked).toEqual([
    { first: 1, last: 1 },
    { first: 2, last: 2 },
  ])
})
