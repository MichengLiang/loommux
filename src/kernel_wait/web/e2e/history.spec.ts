/*
 * 按号取历史：索引由槽位的格子号推出（N 就是卡片上的 In [n]），点哪一格才取哪一格；原文那一栏只在槽位已经不认这一格
 * 时才问历史。与 smoke.spec.ts 共用 e2e/serve.ts 起的那台守护进程，kernel 名字各用各的。
 */
import { expect, test, type APIRequestContext } from '@playwright/test'

const state = async (request: APIRequestContext, name: string) =>
  (await (await request.get(`/objects/${name}/snapshot`)).json()).state

test('翻历史按格号取：点哪一格才取哪一格，请求里是那一格的 first 与 last', async ({
  page,
  request,
}) => {
  const name = 'stair'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  const submit = async (number: number, source: string) => {
    const sent = await request.post(`/objects/${name}/commands/submit`, { data: { source } })
    expect(sent.ok()).toBe(true)
    await expect
      .poll(async () => (await state(request, name)).cell.number, { timeout: 30_000 })
      .toBe(number)
    await expect
      .poll(async () => (await state(request, name)).cell.status, { timeout: 30_000 })
      .toBe('ok')
  }
  await submit(1, "print('first')")
  await submit(2, "print('second')")

  // 翻历史发出去的每一条都留在这里：整条命一次取回时，第一条是 values 为空的。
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
  // 说明行一开始就是全的：格子号从 1 连续到槽位上的 In [2]，不必先取回来。
  await expect(card).toContainText('第 1 次拉起')
  await expect(card).toContainText('In[1]–In[2]')
  await expect(card).toContainText('重启或回收时删掉')

  // 点第 1 格：只问这一格，没有一次是空参数。
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  await expect(card.getByText("print('first')")).toBeVisible()
  expect(asked).toEqual([{ first: 1, last: 1 }])

  // 同一个号不再问第二次：回到此刻再点它，取的是按号缓存。
  await card.getByRole('button', { name: '回到此刻' }).click()
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  expect(asked).toEqual([{ first: 1, last: 1 }])
})

test('21 格的一生：索引只画最近 20 格，更早往回移、跳到直接取那一格，此刻只标槽位里这一格', async ({
  page,
  request,
}) => {
  const name = 'shelf'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  for (let number = 1; number <= 21; number += 1) {
    const sent = await request.post(`/objects/${name}/commands/submit`, {
      data: { source: `print(${number})` },
    })
    expect(sent.ok()).toBe(true)
    await expect
      .poll(async () => (await state(request, name)).cell.number, { timeout: 30_000 })
      .toBe(number)
    await expect
      .poll(async () => (await state(request, name)).cell.status, { timeout: 30_000 })
      .toBe('ok')
  }

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await card.getByRole('button', { name: '历史' }).click()
  await expect(card).toContainText('In[1]–In[21]')

  // 最近 20 格：In [2] … In [21]。此刻只标槽位里这一格。
  await expect(card.getByRole('button', { name: '第 2 格' })).toBeVisible()
  await expect(card.getByRole('button', { name: '第 21 格' })).toBeVisible()
  await expect(card.getByRole('button', { name: '第 1 格' })).toHaveCount(0)
  await expect(card.getByRole('button', { name: '第 21 格' })).toContainText('此刻')
  await expect(card.getByRole('button').filter({ hasText: '此刻' })).toHaveCount(1)

  // 更早把窗口往回移一窗：槽位里那一格不在这扇窗里，就没有哪一格被标成此刻。
  await card.getByRole('button', { name: '更早' }).click()
  await expect(card.getByRole('button', { name: '第 1 格' })).toBeVisible()
  await expect(card.getByRole('button', { name: '第 2 格' })).toHaveCount(0)
  await expect(card.getByRole('button').filter({ hasText: '此刻' })).toHaveCount(0)

  // 窗口退到从前也点得开：只取这一格。
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  await expect(card.getByRole('region', { name: '输出' })).toContainText('1')

  // 跳到第 2 格：窗口挪到那一格收尾，并把它取回来。
  await card.getByRole('textbox', { name: '跳到第几格' }).fill('2')
  await card.getByRole('button', { name: '跳到' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-2')
  await expect(card.getByRole('region', { name: '输出' })).toContainText('2')
  await expect(card.getByRole('button', { name: '第 3 格' })).toHaveCount(0)

  // 更新回到最近那一窗：第 21 格又把此刻标回来。
  await card.getByRole('button', { name: '更新' }).click()
  await expect(card.getByRole('button', { name: '第 21 格' })).toContainText('此刻')
  await expect(card.getByRole('button', { name: '第 1 格' })).toHaveCount(0)
})

test('历史交回空列表：说这一生没有这一格，不拿槽位上那一格冒充', async ({ page, request }) => {
  const name = 'mason'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  const submit = async (number: number, source: string) => {
    const sent = await request.post(`/objects/${name}/commands/submit`, { data: { source } })
    expect(sent.ok()).toBe(true)
    await expect
      .poll(async () => (await state(request, name)).cell.number, { timeout: 30_000 })
      .toBe(number)
    await expect
      .poll(async () => (await state(request, name)).cell.status, { timeout: 30_000 })
      .toBe('ok')
  }
  await submit(1, "print('first')")
  await submit(2, "print('second')")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  // 这一格在这一生的历史里没有号（被中止、丢失或属于上一生）时，守护者交回的就是空列表。
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as { name?: string }
    if (body.name === 'history') {
      await route.fulfill({ json: { value: [] } })
      return
    }
    await route.continue()
  })
  await card.getByRole('button', { name: '历史' }).click()
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card).toContainText('这一生没有 In[1] 这一格（被中止，或属于上一生）。')
  // 点的那一格没有东西，就不要原地画槽位上那一格：那会让人以为点错了。
  await expect(card.getByRole('heading', { name: /In \[2\]:/ })).toHaveCount(0)
})

test('原文：槽位还认这一格时不问历史、不轮询；槽位被后来的格子夺走才按票号取', async ({
  page,
  request,
}) => {
  const name = 'quill'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  const asked: Record<string, unknown>[] = []
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history') asked.push(body.values ?? {})
    await route.continue()
  })

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: name }).click()
  await page.getByLabel('代码').fill("print('first')")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText('first', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('first')

  // 槽位还认这一格：原文就在手上，一次历史都不问，也就不轮询。
  await page.waitForTimeout(1_000)
  expect(asked).toEqual([])

  // 别人交了第二格，槽位不再认它：这才凭票号去取，取到的仍是刚才交的那一格。
  const sent = await request.post(`/objects/${name}/commands/submit`, {
    data: { source: "print('second')" },
  })
  expect(sent.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).cell.status, { timeout: 30_000 })
    .toBe('ok')
  await expect(original).toContainText('first')
  await expect
    .poll(async () => asked.filter((values) => values.ticket === 'cell-1').length, {
      timeout: 20_000,
    })
    .toBeGreaterThan(0)
})
