/// <reference lib="dom" />
/*
 * 按号取历史：索引由槽位的格子号推出（N 就是卡片上的 In [n]），点哪一格才取哪一格；原文那一栏只在槽位已经不认这一格
 * 时才问历史。每条测试有自己的守护进程（e2e/fixtures.ts）。
 *
 * 引用 dom 是为了最后那条用例：它在页面里逐帧读 getComputedStyle 与 requestAnimationFrame，而 e2e 的 tsconfig 只有
 * ES2023（跑在 Node 上，页面里的东西本来不在这一侧的类型里）。
 */
import { expect, test } from './fixtures.ts'

import { hold, kernel, state, submit } from './api.ts'

test('翻历史按格号取：点哪一格才取哪一格，请求里是那一格的 first 与 last', async ({
  page,
  request,
}) => {
  const name = 'stair'
  await kernel(request, name)

  await submit(request, name, 1, "print('first')")
  await submit(request, name, 2, "print('second')")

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
  // 说明行一开始就是全的：格子号从 1 连续到槽位上的 In [2]，不必先取回来。三样都钉在说明行自己那一段上：
  // 卡片头部也写着第几次拉起，钉整张卡的话说明行丢了这句也照样绿。
  const history = card.getByRole('region', { name: '这一生的历史' })
  await expect(history).toContainText('第 1 次拉起')
  await expect(history).toContainText('In[1]–In[2]')
  await expect(history).toContainText('重启或回收时删掉')

  // 翻开只探一次槽位上那个号（重启以后它可能不属于这一生），不是整条命。
  await expect.poll(async () => asked.length).toBe(1)
  expect(asked).toEqual([{ first: 2, last: 2 }])

  // 点第 1 格：只问这一格，没有一次是空参数。
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  await expect(card.getByText("print('first')")).toBeVisible()
  expect(asked).toEqual([
    { first: 2, last: 2 },
    { first: 1, last: 1 },
  ])

  // 同一个号不再问第二次：回到此刻再点它，取的是按号缓存。
  await card.getByRole('button', { name: '回到此刻' }).click()
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  expect(asked).toEqual([
    { first: 2, last: 2 },
    { first: 1, last: 1 },
  ])
})

test('21 格的一生：索引只画最近 20 格，更早往回移、跳到直接取那一格，此刻只标槽位里这一格', async ({
  page,
  request,
}) => {
  const name = 'shelf'
  await kernel(request, name)

  for (let number = 1; number <= 21; number += 1) {
    await submit(request, name, number, `print(${number})`)
  }

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await card.getByRole('button', { name: '历史' }).click()
  await expect(card.getByRole('region', { name: '这一生的历史' })).toContainText('In[1]–In[21]')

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
  await kernel(request, name)

  await submit(request, name, 1, "print('first')")
  await submit(request, name, 2, "print('second')")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  /*
    这一格在这一生的历史里没有号（被中止、丢失或属于上一生）时，守护者交回的就是空列表。
    只把第 1 格换掉：翻开面板时那一次探测问的是槽位上那个号（2），照常问守护者，索引才画得出来。
  */
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history' && body.values?.first === 1) {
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
  await kernel(request, name)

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

  /*
    槽位还认这一格：原文就在手上，一次历史都不问，也就不轮询。“没有发过”只能看一段时间：轮询的缺陷只在这一秒里才现形，
    又没有一个“已经决定不问了”的事实可以等。这一秒只会漏报（机器慢时轮询的间隔可能落在窗口之外），不会在没有缺陷时
    失败（docs/explanation/testing.rst 的“判据只取决于被测的树”第 4 条）。
  */
  await page.waitForTimeout(1_000)
  expect(asked).toEqual([])

  // 别人交了第二格，槽位不再认它：这才凭票号去取，取到的仍是刚才交的那一格。
  await submit(request, name, 2, "print('second')")
  await expect(original).toContainText('first')
  await expect
    .poll(async () => asked.filter((values) => values.ticket === 'cell-1').length, {
      timeout: 20_000,
    })
    .toBeGreaterThan(0)
})

test('一眼被拒时右栏仍是上一眼：没有交回一页，就按敲的那条路读', async ({ page, request }) => {
  const name = 'squint'
  await kernel(request, name)
  // 槽位里先放一格：没有这一页时，按槽位读就会拿它冒充那一眼。
  await submit(request, name, 1, "print('cell')")

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: name }).click()
  await page.getByLabel('代码').fill('1 + 2')
  await page.getByRole('button', { name: '看一眼并等' }).click()
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('look-1')

  /*
    重启之后 kernel 还在起：这一眼被门拒掉（409），没有交回一页，也就没有 X-Kernel-Wait-Slot。
    那一刻右边读的仍是上一眼——问的是一眼就看上一眼，不是拿槽位里 cell-1 冒充。
  */
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')
  const restarted = await request.post(`/objects/${name}/commands/restart`, { data: {} })
  expect(restarted.ok()).toBe(true)
  await page.getByRole('button', { name: '看一眼并等' }).click()
  await expect(page.getByRole('heading', { name: /HTTP 409/ })).toBeVisible({ timeout: 20_000 })
  await expect(original).toContainText('look-1')
  await expect(original).toContainText('1 行，2 字')
  await expect(original).not.toContainText('cell-1')
})

test('历史里一再没有写下的输出：说历史里还没有写下，不拿它正在跑冒充', async ({
  page,
  request,
}) => {
  const name = 'tardy'
  await kernel(request, name)

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: name }).click()
  await page.getByLabel('代码').fill("print('first')")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText('first', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('first')

  /*
    记录线程一直没把输出写进这一格的历史：再交一格把槽位换掉，原文这一栏才会凭票号去问历史，而历史一再交回
    output: null（useEntry 追 40 次、约 4 秒后放弃）。那一刻说的必须是“历史里还没有写下”，不许再说“它正在跑”：
    槽位被换掉说明这一格必然已经结束（kernel 一次只执行一格、忙时拒收）。
  */
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history' && typeof body.values?.ticket === 'string') {
      const ticket = body.values.ticket
      await route.fulfill({
        json: { value: [{ number: 1, ticket, source: "print('first')", output: null }] },
      })
      return
    }
    await route.continue()
  })
  await submit(request, name, 2, "print('second')")

  await expect(original).toContainText('历史里还没有写下这一格的输出', { timeout: 20_000 })
  await expect(original).not.toContainText('它正在跑')
})

test('跳到槽位里那一格就是回到此刻：头仍写 In [n] 与成功，不冒充取自历史', async ({
  page,
  request,
}) => {
  const name = 'spring'
  await kernel(request, name)
  await submit(request, name, 1, "print('only')")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await card.getByRole('button', { name: '历史' }).click()
  // 只有一格：说明行写 In[1]，不写 In[1]–In[1]（同一个号写两遍）。
  const history = card.getByRole('region', { name: '这一生的历史' })
  await expect(history).toContainText('In[1]')
  await expect(history).not.toContainText('–')

  // “跳到”和点索引是同一件事：给的是槽位里这一格，就该回到此刻，不发 history，也不换成历史里的那一格。
  await card.getByRole('textbox', { name: '跳到第几格' }).fill('1')
  await card.getByRole('button', { name: '跳到' }).click()
  await expect(card.getByRole('heading', { name: /In \[1\]:/ })).toContainText('成功')
  await expect(card.getByRole('heading', { name: /取自历史/ })).toHaveCount(0)
  await expect(card.getByRole('button', { name: '回到此刻' })).toHaveCount(0)
})

test('重启以后面板不报上一生的号：说明行不写上一生的区间，索引说槽位上还是上一生的格子', async ({
  page,
  request,
}) => {
  const name = 'rebirth'
  await kernel(request, name)

  await submit(request, name, 1, "print('first')")
  await submit(request, name, 2, "print('second')")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  await card.getByRole('button', { name: '历史' }).click()
  await expect(card).toContainText('In[1]–In[2]')

  // 重启：新的这一生零格，而槽位还挂着上一生的 In[2]（restart 不清 cell）。
  const restarted = await request.post(`/objects/${name}/commands/restart`, { data: {} })
  expect(restarted.ok()).toBe(true)
  await expect.poll(async () => (await state(request, name)).launch, { timeout: 30_000 }).toBe(2)
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')

  // 面板问一次“这一生有这个号吗”：没有。说明行与索引都不许再报上一生的号。
  const history = card.getByRole('region', { name: '这一生的历史' })
  await expect(card).toContainText('槽位上还是上一生的格子', { timeout: 20_000 })
  await expect(history).toContainText('第 2 次拉起')
  await expect(history).not.toContainText('In[1]–In[2]')
  await expect(card.getByRole('button', { name: '第 2 格' })).toHaveCount(0)
})

test('跑完却没有输出的格子：原文说没有输出，不是还没有写下', async ({ page, request }) => {
  const name = 'silent'
  await kernel(request, name)

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await page.getByRole('option').filter({ hasText: name }).click()
  await page.getByLabel('代码').fill('x = 1')
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText(/In \[1\]/, { timeout: 20_000 })

  // 这一格跑完了、output 是空字符串：说“没有输出”，不是“还没有写下”（那是还在跑或进程死在这一格的说法）。
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('这一格没有输出。')
  await expect(original).not.toContainText('还没有写下输出')
})

test('点开历史不把卡片压扁：只有位置参与动画，尺寸即时变', async ({ page, request }) => {
  const name = 'molding'
  await kernel(request, name)
  await submit(request, name, 1, "print('grow')")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  /*
    点开「历史」之前开始逐帧采这张卡自己的 transform：`layout` 会让卡片按尺寸缩放（实测 scaleY 从 0.52 回到 1，
    整张卡的字先被压扁），`layout="position"` 只动位置，尺寸即时变。matrix(a, b, c, d, e, f) 里的 d 是竖轴上的缩放。
  */
  await card.evaluate((node) => {
    const seen = { ticks: 0, scales: [] as number[], done: false }
    ;(window as unknown as { seen: typeof seen }).seen = seen
    const started = performance.now()
    const tick = () => {
      seen.ticks += 1
      const match = /matrix\(([^)]+)\)/.exec(getComputedStyle(node).transform)
      if (match !== null) seen.scales.push(Number(match[1].split(',')[3]))
      if (performance.now() - started < 800) requestAnimationFrame(tick)
      else seen.done = true
    }
    requestAnimationFrame(tick)
  })
  await card.getByRole('button', { name: '历史' }).click()
  // 等采样自己采满那 800ms：机器慢时一帧会晚到，按墙钟等 900ms 可能在它采完之前就去读。
  await page.waitForFunction(() => (window as unknown as { seen: { done: boolean } }).seen.done)
  const seen = await page.evaluate(
    (): { ticks: number; scales: number[] } =>
      (window as unknown as { seen: { ticks: number; scales: number[] } }).seen,
  )
  // 采样真的在跑（否则下面的断言永远绿），而且没有哪一帧把卡片压扁过。
  expect(seen.ticks).toBeGreaterThan(10)
  expect(seen.scales.filter((scale) => Math.abs(scale - 1) > 0.01)).toEqual([])
})

/** 逐帧采到的一样东西：卡片高度、下面那张卡的位置、这一块里有没有那句占位、在不在取、索引按着哪一格。 */
interface Frame {
  height: number
  top: number
  placeholder: boolean
  busy: boolean
  pressed: string
}

test('点一个没取过的号：取数被按住的那一段一帧都不动，取回来了才整块换掉', async ({
  page,
  request,
}) => {
  /*
    两张卡片叠在同一列里：wall 是被量的那一张，wall2 排在它下面（卡片按名字排）。上面那一张的高度一变，下面那张的
    位置就被推着走——量它的 top 就是量「这一块塌没塌」。
  */
  const name = 'wall'
  const under = 'wall2'
  await Promise.all([kernel(request, name), kernel(request, under)])
  await submit(request, name, 1, "print('first')")
  // 第 2 格排满 30 行：占位那一句要是一行一行画出来，整张卡会立刻矮掉几百像素。
  await submit(request, name, 2, "print('\\n'.join(f'line {i}' for i in range(30)))")

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}`, exact: true })
  const below = page.getByRole('article', { name: `kernel ${under}`, exact: true })
  await expect(card.getByText('In [2]:')).toBeVisible()
  await expect(below).toBeVisible()

  /*
    拦住第 1 格的历史，按住到这条用例采够了帧再放（等于一台慢一点的守护者）：这一段里屏幕一帧都不许动。由用例放开，
    不按时长：机器慢时，按住 300ms 可能在采样开始之前就放开了，测的就不是“按住的那一段”。
  */
  const held = hold()
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history' && body.values?.first === 1) await held.opened
    await route.continue()
  })
  await card.getByRole('button', { name: '历史' }).click()
  await expect(card.getByRole('region', { name: '这一生的历史' })).toContainText('In[1]–In[2]')

  /*
    翻开面板会让下面那张卡移一段（layout="position" 的位置动画 240ms）：等它站住再开始采。站住是一个留下来的事实：
    Motion 动画期间在卡上写 transform，动画结束写回 none。不比两次量出的位置：机器卡顿时两次之间画面没动，动画却还没完。
  */
  const resting = (node: Element) => getComputedStyle(node).transform === 'none'
  await expect
    .poll(async () => (await card.evaluate(resting)) && (await below.evaluate(resting)))
    .toBe(true)

  // 点下去：索引立刻按着第 1 格，屏幕还画着此刻这一格。从这一帧起每帧记一次。
  await card.getByRole('button', { name: '第 1 格' }).click()
  await card.evaluate((node, underName) => {
    const below = document.querySelector(`article[aria-label="kernel ${underName}"]`)
    if (below === null) throw new Error(`下面那张卡不在：kernel ${underName}`)
    const frames: Frame[] = []
    const sampling = { frames, stop: false }
    ;(window as unknown as { sampling: typeof sampling }).sampling = sampling
    const tick = () => {
      if (sampling.stop) return
      const pressed = node.querySelector('[aria-pressed="true"]')
      frames.push({
        height: Math.round(node.getBoundingClientRect().height),
        top: Math.round(below.getBoundingClientRect().top),
        placeholder: node.textContent.includes('正在从历史里取'),
        busy: node.querySelector('[aria-busy="true"]') !== null,
        pressed: pressed?.getAttribute('aria-label') ?? '',
      })
      requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  }, under)
  // 只采按住的这一段：采够帧数就停、再放开。放开以后本来就该换，换的是整块、不是一行字。
  await page.waitForFunction(
    () => (window as unknown as { sampling: { frames: Frame[] } }).sampling.frames.length >= 15,
  )
  const frames = await page.evaluate(() => {
    const sampling = (window as unknown as { sampling: { frames: Frame[]; stop: boolean } })
      .sampling
    sampling.stop = true
    return sampling.frames
  })
  held.release()

  /*
    逐帧看到的（实测：按住的那一段里 15 帧）：卡片高度一直是 681、下面那张卡的 top 一直是 1138，一帧都没变；整张卡里
    一次都没有出现那句占位；索引每一帧都按在第 1 格上；aria-busy 每一帧都在。点的那一下由索引回答，屏幕等新的那一格
    到了再整块换掉。修之前（chosen 一变就画占位）这同一条用例在第二帧就红：高度 681 → 266、top 1138 → 723。
  */
  expect(frames.length).toBeGreaterThan(8)
  expect([...new Set(frames.map((frame) => frame.height))]).toHaveLength(1)
  expect([...new Set(frames.map((frame) => frame.top))]).toHaveLength(1)
  expect(frames.filter((frame) => frame.placeholder)).toEqual([])
  expect([...new Set(frames.map((frame) => frame.pressed))]).toEqual(['第 1 格'])
  // 在取这件事写着 aria-busy 上（读屏知道在取），不是画成一行字。
  expect(frames.every((frame) => frame.busy)).toBe(true)

  // 放开以后整块换成第 1 格：头写取自历史、票号 cell-1，代码与原文都是那一格的。
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-1')
  await expect(card.getByText("print('first')")).toBeVisible()
  await expect(card.getByRole('region', { name: '输出' })).toContainText('first')
  await expect(card.getByText('正在从历史里取')).toHaveCount(0)
})

test('慢的响应不许落到别的格子上：读者已经在看第 5 格，第 3 格的失败回来只进缓存', async ({
  page,
  request,
}) => {
  /*
    六格：点第 5 格时它不是“此刻”那一格，那才是一次真的取数（点最新的那一格是回到此刻，不问历史）。
  */
  const name = 'race'
  await kernel(request, name)
  for (let number = 1; number <= 6; number += 1) {
    await submit(request, name, number, `print(${number})`)
  }

  // 第 3 格的历史：按住到读者已经在看第 5 格，再回一个 500。由用例放开，不按时长：机器慢时，慢 400ms 可能在读者点到
  // 第 5 格之前就回来了，测的就不是“晚到的响应”。
  const held = hold()
  await page.route('**/commands', async (route) => {
    const body = JSON.parse(route.request().postData() ?? '{}') as {
      name?: string
      values?: Record<string, unknown>
    }
    if (body.name === 'history' && body.values?.first === 3) {
      await held.opened
      // 服务端的错误信封（protocol/errors.py）：错话在 error.message 里，error.data 必须在。
      await route.fulfill({
        status: 500,
        json: { error: { message: '第 3 格在历史里出了错', data: {} } },
      })
      return
    }
    await route.continue()
  })

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}`, exact: true })
  await card.getByRole('button', { name: '历史' }).click()
  await expect(card.getByRole('region', { name: '这一生的历史' })).toContainText('In[1]–In[6]')

  // 点第 3 格（这一格的取数被按住），立刻点第 5 格（它立刻回来）。
  await card.getByRole('button', { name: '第 3 格' }).click()
  await card.getByRole('button', { name: '第 5 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-5')
  await expect(card.getByRole('region', { name: '输出' })).toContainText('5')

  /*
    第 3 格的失败这时才回来。没有人在等它了：面板上不许冒出属于第 3 格的那句话，这一块也不许被换成第 3 格——
    慢的请求回来时只把数据放进按号的缓存。断言“没冒出来”之前，先等页面已经收下这个响应、又画过两帧：它要冒，这时已经冒了。
  */
  const failed = page.waitForResponse(
    (response) => response.status() === 500 && response.url().endsWith('/commands'),
  )
  held.release()
  await (await failed).finished()
  await page.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
  )
  await expect(card.getByRole('heading', { name: /取自历史/ })).toContainText('cell-5')
  await expect(card.getByRole('region', { name: '输出' })).toContainText('5')
  await expect(card.getByRole('alert')).toHaveCount(0)
  await expect(card).not.toContainText('第 3 格在历史里出了错')
  await expect(card).not.toContainText('没有取回来')
  // 也没有谁一直挂着“在取”。
  await expect(card.locator('[aria-busy="true"]')).toHaveCount(0)
})
