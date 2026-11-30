import { expect, test } from '@playwright/test'

import { kernel, state, submit } from './api.ts'
import { PORT } from './serve.ts'

test('Agent 视角原样显示门交回的那一页，原文整段在旁边；kernel 们一页写着 In [1]', async ({
  page,
  request,
}) => {
  const created = await request.post('/objects/daemon/commands/create', { data: { name: 'build' } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, 'build')).status, { timeout: 30_000 })
    .toBe('idle')

  await page.goto('/#/agent')
  /*
    自己选 kernel：页面在没有草稿时取目录里排第一的那个，别的测试 kernel 排在 build 前面时这一格就交到别人身上
    （In [1] 被顶成 In [3]，红在一个与这条用例无关的地方）。
    option 的名字是子串匹配：名字以 build 开头的另一个 kernel 也会命中。目录按名字排序，build 排在它前面，所以取第一个。
  */
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: 'build' }).first().click()
  await page.getByLabel('代码').fill("for i in range(4000): print(i, 'x' * 40)")
  await page.getByRole('button', { name: '交一格并等' }).click()
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('输出已省略', { timeout: 20_000 })
  await expect(read).toContainText(/In \[1\] · (\d+ ms|\d+\.\d s):/)
  // 那一页省略了输出，原文一侧仍是整段：kernel 对象上存的就是原文，上界只在交付那一页上。
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('4000 行')
  await expect(original).toContainText(`3999 ${'x'.repeat(40)}`)

  // 只换 hash 是同一个文档里换页：Agent 视角释放目录、kernel 们在同一次提交里再持有，名单要接着在（Hypermorph#136）。
  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: 'kernel build' })
  await expect(card.getByText('In [1]:')).toBeVisible()
  await expect(card.getByText('空闲')).toBeVisible()
})

test('看板写着最后操作；照筛选选中、存成自动回收再关掉；勾一个、确认，它带着看到的最后操作被回收，行随之消失', async ({
  page,
  request,
}) => {
  const created = await request.post('/objects/daemon/commands/create', { data: { name: 'stale' } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, 'stale')).status, { timeout: 30_000 })
    .toBe('idle')

  await page.goto('/#/kernels')
  await expect(page.getByRole('region', { name: '自动回收' })).toContainText('关：')
  const board = page.getByRole('region', { name: '各 kernel' })
  await expect(board.getByRole('columnheader', { name: '最后操作' })).toBeVisible()
  const row = board.getByRole('row').filter({ hasText: 'stale' })
  await expect(row).toContainText('刚刚')

  // 没人声明过在场的 stale 在没声明的一组。筛选问看板的 select：不按时间、在跑的不选，刚申请的 stale 合上；只选在跑的，它不合。
  const undeclared = board.getByRole('region', { name: '没声明的一组' })
  const minutes = undeclared.getByLabel('最后操作超过')
  await minutes.fill('')
  await undeclared.getByRole('button', { name: '选中合筛选的' }).click()
  await expect(row.getByRole('checkbox', { name: '选中 stale' })).toBeChecked()
  await undeclared.getByRole('group', { name: '在跑的' }).getByText('只选').click()
  await undeclared.getByRole('button', { name: '选中合筛选的' }).click()
  await expect(row.getByRole('checkbox', { name: '选中 stale' })).not.toBeChecked()

  // 同一个筛选存成自动回收：没有时间，守护者拒收并说出原因；写上时间就存下，页面写着存的是哪一个，再关掉。
  await undeclared.getByRole('button', { name: '设为自动回收' }).click()
  await expect(undeclared.getByRole('status')).toContainText('要写时间')
  await minutes.fill('60')
  await undeclared.getByRole('button', { name: '设为自动回收' }).click()
  const policy = page.getByRole('region', { name: '自动回收' })
  await expect(policy).toContainText(
    '没声明的一组：最后操作超过 60 分钟的 kernel 由守护者收掉，只收在跑的',
  )
  await policy.getByRole('button', { name: '关掉没声明的一组的自动回收' }).click()
  await expect(policy).toContainText('关：')

  await row.getByRole('checkbox', { name: '选中 stale' }).click()
  await board.getByRole('button', { name: '回收选中的（1）' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: '回收', exact: true }).click()
  await expect(board.getByRole('list', { name: '回收的结果' })).toContainText('stale：收了')
  await expect(board.getByRole('row').filter({ hasText: 'stale' })).toHaveCount(0, {
    timeout: 20_000,
  })
})

test('在场：点一下的 kernel 进有声明的一组，看板与卡片写着刚刚在场；这一组按离开多久选中，存成这一组的自动回收再关掉', async ({
  page,
  request,
}) => {
  await kernel(request, 'present')
  // 点一下（docs/explanation/design.rst 的“在场”）：在场簿的公开命令，谁都能按。
  const beat = await request.post('/objects/presence/commands/heartbeat', {
    data: { name: 'present' },
  })
  expect(beat.ok()).toBe(true)

  await page.goto('/#/kernels')
  const board = page.getByRole('region', { name: '各 kernel' })
  const declared = board.getByRole('region', { name: '有声明的一组' })
  const row = declared.getByRole('row').filter({ hasText: 'present' })
  await expect(row.getByRole('cell').nth(4)).toHaveText('刚刚')
  await expect(row.getByRole('cell').nth(4)).toHaveAttribute('title', /^最后见到 /)
  await expect(
    board
      .getByRole('region', { name: '没声明的一组' })
      .getByRole('row')
      .filter({ hasText: 'present' }),
  ).toHaveCount(0)
  await expect(page.getByRole('article', { name: 'kernel present' })).toContainText('在场：刚刚')

  // 离开不限、最后操作不限：此刻没人按住的 present 合上。
  const away = declared.getByLabel('离开超过')
  await away.fill('')
  await declared.getByRole('button', { name: '选中合筛选的' }).click()
  await expect(row.getByRole('checkbox', { name: '选中 present' })).toBeChecked()

  await away.fill('30')
  await declared.getByRole('button', { name: '设为自动回收' }).click()
  const policy = page.getByRole('region', { name: '自动回收' })
  await expect(policy).toContainText(
    '有声明的一组：离开超过 30 分钟的 kernel 由守护者收掉，在跑的不收',
  )
  await policy.getByRole('button', { name: '关掉有声明的一组的自动回收' }).click()
  await expect(policy).toContainText('关：')

  // 别的用例数着看板的行：收掉它，不留给后面。
  const recycled = await request.post('/objects/present/commands/recycle', { data: {} })
  expect(recycled.ok()).toBe(true)
})

test('一组 kernel：孩子缩在父 kernel 下面，回收父 kernel 时确认里写着连同几个子 kernel，整组一起走', async ({
  page,
  request,
}) => {
  for (const data of [{ name: 'team' }, { name: 'helper', parent: 'team' }]) {
    const created = await request.post('/objects/daemon/commands/create', { data })
    expect(created.ok()).toBe(true)
  }
  for (const name of ['team', 'team/helper']) {
    await expect
      .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
      .toBe('idle')
  }

  await page.goto('/#/kernels')
  const board = page.getByRole('region', { name: '各 kernel' })
  await expect(board.getByRole('row').filter({ hasText: 'team/helper' })).toBeVisible()

  await board.getByRole('checkbox', { name: '选中 team', exact: true }).click()
  await board.getByRole('button', { name: '回收选中的（1）' }).click()
  const dialog = page.getByRole('alertdialog')
  await expect(dialog).toContainText('连同 1 个子 kernel：team/helper')
  await dialog.getByRole('button', { name: '回收', exact: true }).click()
  await expect(board.getByRole('row').filter({ hasText: 'team' })).toHaveCount(0, {
    timeout: 20_000,
  })
})

test('kernel 卡片的回收不要人填什么：确认里写着名字、看到的最后操作与连同的子 kernel；看到以后有人用过它就不收', async ({
  page,
  request,
}) => {
  for (const data of [{ name: 'desk' }, { name: 'aide', parent: 'desk' }]) {
    const created = await request.post('/objects/daemon/commands/create', { data })
    expect(created.ok()).toBe(true)
  }
  for (const name of ['desk', 'desk/aide']) {
    await expect
      .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
      .toBe('idle')
  }

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: 'kernel desk', exact: true })
  await card.getByRole('button', { name: '回收 kernel' }).click()
  const dialog = page.getByRole('alertdialog')
  await expect(dialog).toContainText('回收 desk？这件事撤不回来')
  await expect(dialog).toContainText('带着你看到的最后操作')
  await expect(dialog).toContainText('连同 1 个子 kernel：desk/aide')
  await expect(dialog.getByRole('textbox')).toHaveCount(0)

  // 确认开着时有人看了一眼 desk：它的最后操作变了，带着打开确认时看到的那一刻去收，kernel 拒绝，卡片照原话报出来。
  const looked = await request.post('/objects/desk/commands/look', { data: { source: '1' } })
  expect(looked.ok()).toBe(true)
  await dialog.getByRole('button', { name: '回收', exact: true }).click()
  await expect(card.getByRole('alert')).toContainText('在你看到以后又被操作过')

  // 再打开确认，带上此刻看到的那一刻：收了，整组一起走。
  await card.getByRole('button', { name: '回收 kernel' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: '回收', exact: true }).click()
  await expect(page.getByRole('article', { name: 'kernel desk', exact: true })).toHaveCount(0, {
    timeout: 20_000,
  })
  await expect(page.getByRole('article', { name: 'kernel desk/aide', exact: true })).toHaveCount(
    0,
    {
      timeout: 20_000,
    },
  )
})

test('卡片量得到一格跑了多久，也把这一生的历史翻得开：翻到第 1 格看到它的代码与原文，回到此刻是第 2 格', async ({
  page,
  request,
}) => {
  const name = 'chronicle'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  await submit(request, name, 1, "print('first')")

  // 一格的时间：kernel 打在消息头里的两个时刻之差，写成人读的毫秒或一位小数的秒。
  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await expect(card.getByRole('heading', { name: /In \[1\]:/ })).toContainText(/\d+ ms|\d+\.\d s/)

  await submit(request, name, 2, "print('second')")
  await expect(card.getByRole('heading', { name: /In \[2\]:/ })).toBeVisible()

  // 历史：索引与说明都在，说明写出这一生是第几次拉起、历史里有哪几格、重启与回收就没了。三样钉在说明行自己那一段上：
  // 卡片头部也写着第几次拉起，钉整张卡的话说明行丢了这句也照样绿。
  await card.getByRole('button', { name: '历史' }).click()
  const caption = card.getByRole('region', { name: '这一生的历史' })
  await expect(caption).toContainText('第 1 次拉起')
  await expect(caption).toContainText('In[1]–In[2]')
  await expect(caption).toContainText('重启或回收时删掉')

  // 点第 1 格：上面这一块换成它，头部写取自历史、不写状态（历史库不记状态与耗时）。
  await card.getByRole('button', { name: '第 1 格' }).click()
  const recalled = card.getByRole('heading', { name: /取自历史/ })
  await expect(recalled).toContainText('cell-1')
  await expect(recalled).not.toContainText('成功')
  await expect(card.getByText("print('first')")).toBeVisible()
  await expect(card.getByRole('region', { name: '输出' })).toContainText('first')
  await expect(card.getByText("print('second')")).toHaveCount(0)

  // 回到此刻：槽位里的那一格又是第 2 格。
  await card.getByRole('button', { name: '回到此刻' }).click()
  await expect(card.getByRole('heading', { name: /In \[2\]:/ })).toContainText('成功')
  await expect(card.getByText("print('second')")).toBeVisible()
  await expect(card.getByRole('region', { name: '输出' })).toContainText('second')
})

test('历史里的一格从头读、展开只属于它自己；索引里“此刻”那一格点开就是回到此刻', async ({
  page,
  request,
}) => {
  const name = 'ledger'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  // 两格各 300 行：一格放不下，读者要能收起、也能从头读到尾。
  const lines = (mark: string) => `print('\\n'.join(f'${mark} {i}' for i in range(300)))`
  await submit(request, name, 1, lines('a'))
  await submit(request, name, 2, lines('b'))
  await submit(request, name, 3, "print('third')")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await card.getByRole('button', { name: '历史' }).click()

  // 旧的一格从第一行读起：滚动区停在顶部（贴底是给还在长的那一格的）。
  await card.getByRole('button', { name: '第 1 格' }).click()
  const output = card.getByRole('region', { name: '输出' })
  await expect(output).toContainText('a 299')
  expect(await output.evaluate((box: unknown) => (box as { scrollTop: number }).scrollTop)).toBe(0)
  // 300 行先只排最后 200 行，前 100 行收在按钮后面。
  expect((await output.locator('pre').innerText()).split('\n')).toHaveLength(200)
  await card.getByRole('button', { name: '前面还有 100 行' }).click()
  await expect(card.getByRole('button', { name: '前面还有 100 行' })).toHaveCount(0)
  expect((await output.locator('pre').innerText()).split('\n')).toHaveLength(300)

  // 展开是读那一格时的状态，不跟着走到下一格：换到第 2 格，前面那 100 行又收起来了。
  await card.getByRole('button', { name: '第 2 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-2')
  await expect(card.getByRole('button', { name: '前面还有 100 行' })).toBeVisible()
  await expect(output).toContainText('b 299')

  // 索引里“此刻”那一格就是槽位里这一格：点它是回到此刻，状态与耗时都还在。
  await card.getByRole('button', { name: '第 3 格' }).click()
  await expect(card.getByRole('heading', { name: /In \[3\]:/ })).toContainText('成功')
  await expect(card.getByRole('heading', { name: /In \[3\]:/ })).toContainText(/\d+ ms|\d+\.\d s/)
  await expect(card.getByRole('button', { name: '回到此刻' })).toHaveCount(0)
})

test('看板能按列排序，也能按名字找：查找同时收窄表与卡片，屏幕上的筛选与排序不动回收的依据', async ({
  page,
  request,
}) => {
  for (const name of ['zebra', 'alpha']) {
    const created = await request.post('/objects/daemon/commands/create', { data: { name } })
    expect(created.ok()).toBe(true)
    await expect
      .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
      .toBe('idle')
  }

  await page.goto('/#/kernels')
  const board = page.getByRole('region', { name: '各 kernel' })
  const row = (name: string) => board.getByRole('row').filter({ hasText: name })
  const card = (name: string) => page.getByRole('article', { name: `kernel ${name}` })
  // 谁在上面：比这两行的上下位置——别的用例留下的 kernel 也在这张表里，不比名次比先后。
  const above = async (first: string, second: string) => {
    const [a, b] = await Promise.all([row(first).boundingBox(), row(second).boundingBox()])
    return a !== null && b !== null && a.y < b.y
  }

  // 默认按组：alpha 建得比 zebra 晚，仍排在它前面。
  await expect(row('alpha')).toBeVisible()
  expect(await above('alpha', 'zebra')).toBe(true)

  // 点「最后操作」：默认方向是“最久没动的在上”，先建的 zebra 在上；再点一次反过来。
  const touched = board.getByRole('columnheader', { name: '最后操作' })
  await board.getByRole('button', { name: '最后操作' }).click()
  await expect(touched).toHaveAttribute('aria-sort', 'ascending')
  await expect.poll(async () => above('zebra', 'alpha')).toBe(true)
  await board.getByRole('button', { name: '最后操作' }).click()
  await expect(touched).toHaveAttribute('aria-sort', 'descending')
  await expect.poll(async () => above('alpha', 'zebra')).toBe(true)

  // 按名字找：表与卡片一起收窄；找 zebra 要看到的是 zebra 那块，不是它那一行。
  const search = board.getByRole('textbox', { name: '按名字找' })
  await search.fill('ebr')
  await expect(row('zebra')).toBeVisible()
  await expect(row('alpha')).toHaveCount(0)
  await expect(card('zebra')).toBeVisible()
  await expect(card('alpha')).toHaveCount(0)
  await expect(board.locator('h2')).toContainText(/1 \/ \d+/)

  // 一张不剩时说的是“没有名字里带 zzz 的 kernel”，不是“还没有 kernel”。
  await search.fill('zzz')
  await expect(board).toContainText('没有名字里带 zzz 的 kernel')
  await expect(row('zebra')).toHaveCount(0)
  await expect(card('zebra')).toHaveCount(0)
  await expect(page.getByText('还没有 kernel')).toHaveCount(0)

  // 勾选不随查找清空，回收的依据也不随屏幕变：被筛掉的 alpha 仍在“已选”里，确认里还是它。
  await search.fill('')
  await board.getByRole('checkbox', { name: '选中 alpha' }).click()
  await expect(page.getByText('已选 1 个')).toBeVisible()
  await search.fill('ebr')
  await expect(row('alpha')).toHaveCount(0)
  await expect(page.getByText('已选 1 个')).toBeVisible()
  await board.getByRole('button', { name: '回收选中的（1）' }).click()
  await expect(page.getByRole('alertdialog')).toContainText('alpha')
  await page.getByRole('alertdialog').getByRole('button', { name: '再想想' }).click()
})

test('页面底下写着这台机器与这个守护者，卡片上写着 kernel 在哪跑', async ({ page, request }) => {
  const name = 'harbor'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')
  const cwd = (await state(request, name)).cwd as string
  // 机器读数两秒一轮，第一轮来之前那半截不画：先等它到，再断言字。
  await expect
    .poll(async () => (await state(request, 'board')).machine, { timeout: 30_000 })
    .not.toBeNull()

  await page.goto('/#/kernels')
  // 这台机器：可用与总内存写成 GiB，CPU 一位小数。
  const facts = page.getByRole('region', { name: '环境事实' })
  await expect(facts).toContainText(/可用 [\d.]+ GiB \/ [\d.]+ GiB · CPU [\d.]+%/)
  // 这个守护者：解释器，与 kernel 连回来的地址（端口就是这一轮起的服务）。
  await expect(facts).toContainText('python')
  await expect(facts).toContainText(String(PORT))

  // 卡片上写着它在哪跑：路径从快照里取，不写死；截断时全路径在 title 里。
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await expect(card.getByText(cwd)).toBeVisible()
  await expect(card.getByTitle(cwd)).toHaveText(cwd)
})

test('闹钟先响的那一页说在跑、给「接着等」；点它等到这一格跑完', async ({ page, request }) => {
  const name = 'doorway'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  await page.goto('/#/agent')
  // 选择器里每一项写着它此刻的状态（只显示，能不能交由守卫说）。
  await page.getByRole('combobox', { name: 'kernel' }).click()
  const option = page.getByRole('option').filter({ hasText: name })
  await expect(option).toContainText('空闲')
  await option.click()

  /*
    记录线程写历史会慢一拍（Python 侧 waiting.py 的 _recall 为同一件事短轮询）：把 history 的回答按住一会儿，让那个窗口
    稳定出现——槽位还认这一格时，原文一直在手上，不该等历史。
  */
  await page.route('**/commands', async (route) => {
    let asked = ''
    try {
      asked = (JSON.parse(route.request().postData() ?? '{}') as { name?: string }).name ?? ''
    } catch {
      asked = ''
    }
    if (asked === 'history') await new Promise((resolve) => setTimeout(resolve, 1500))
    await route.continue()
  })

  // 格子头里的 --wait 1：门读它，一秒就带着原因回来，代码还在睡。
  await page
    .getByLabel('代码')
    .fill(
      "%%kernel_wait --wait 1 --silence 2\nimport time\nprint('started', flush=True)\ntime.sleep(3)\nprint('done')",
    )
  await page.getByRole('button', { name: '交一格并等' }).click()
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('还在跑', { timeout: 20_000 })
  // 槽位还认这一格的时候，原文一直在手上：答案到的那一刻就该看得到，不是“正在凭票号取”。
  expect(await page.getByRole('region', { name: '原文', exact: true }).innerText()).toContain(
    'started',
  )
  // 为什么醒：门写在响应头上，页面照它说，并给一个接着等。
  const head = page.getByRole('heading', { name: /Agent 读到的那一页/ })
  await expect(head).toContainText('到点了还没结束')
  await page.getByRole('button', { name: '接着等' }).click()
  await expect(read).toContainText('done', { timeout: 20_000 })
  await expect(page.getByRole('button', { name: '接着等' })).toHaveCount(0)
})

test('原文按票号取：别人交了下一格，右边仍是刚才交的那一格的原文', async ({ page, request }) => {
  const name = 'notary'
  const created = await request.post('/objects/daemon/commands/create', { data: { name } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: name }).click()
  await page.getByLabel('代码').fill("print('first')")
  await page.getByRole('button', { name: '交一格并等' }).click()

  // 这一页是哪一格的：门把票号写在响应头上，右边的原文按它取。
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('first', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('cell-1')
  await expect(original).toContainText('first')

  // 别人交了第二格，槽位上的就不是这一格了；原文仍然是对面那一页的那一格。
  await submit(request, name, 2, "print('second')")
  await expect(original).toContainText('first')
  await expect(original).not.toContainText('second')
})
