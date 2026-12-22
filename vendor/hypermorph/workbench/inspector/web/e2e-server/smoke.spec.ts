import { type Locator, type Page } from '@playwright/test'
import { expect, openObject, test } from './fixture.ts'

const openCounter = (page: Page) => openObject(page, 'counter-1')

/** 各块面板此刻的位置与所在的列：列是面板自己的位置（data-column），不是它的父节点。 */
async function layout(page: Page, ids: string[]) {
  return Object.fromEntries(
    await Promise.all(
      ids.map(async (id) => {
        const panel = page.locator(`[data-panel="${id}"]`)
        const column = await panel.evaluate((element) => element.dataset.column)
        return [id, { column, box: await panel.boundingBox() }] as const
      }),
    ),
  )
}

test.beforeEach(async ({ page }) => {
  await page.goto('/')
})

test('侧栏列出宿主里的对象，正文说下一步，署名在侧栏底部', async ({ page }) => {
  await expect(page).toHaveTitle('对象 · Hypermorph 工作台')
  const directory = page.getByRole('navigation', { name: '对象', exact: true })
  // 同类相邻：按类名、再按身份排。
  await expect(directory.getByRole('button')).toHaveText([
    /^counter-1\s*Counter$/,
    /^counter-2\s*Counter$/,
    /^probe-1\s*InspectorProbe$/,
  ])
  await expect(page.getByText('在侧栏的对象列表里选一个对象，打开它的面板。')).toBeVisible()
  await expect(
    page.locator('[data-slot="shell-footer"]').getByRole('region', { name: '页面署名' }),
  ).toContainText('未署名')
})

test('署名来自本次 URL，换 URL 后整页重新加载，空值不猜名字', async ({ page }) => {
  const identity = page.getByRole('region', { name: '页面署名' })
  await page.goto('/?caller=小亮')
  await expect(identity).toContainText('当前署名：小亮')
  await page.goto('/?caller=')
  await expect(identity).toContainText('当前署名：空字符串')
  await page.goto('/')
  await expect(identity).toContainText('当前署名：未署名')
})

test('打开对象后，面板显示字段和命令', async ({ page }) => {
  const panel = await openCounter(page)
  await expect(panel.locator('[data-field="value"]')).toBeVisible()
  await expect(panel.locator('[data-command="add"]').getByRole('button')).toBeEnabled()
  await expect(panel.locator('[data-command="reset"]').getByRole('button')).toBeEnabled()
})

test('面板头说清它是谁：身份、类名、类说明的摘要行与正文，与此刻的版本；折叠时只留摘要', async ({
  page,
}) => {
  const panel = await openObject(page, 'probe-1')
  await expect(panel.locator('[data-class]')).toHaveText('InspectorProbe')
  await expect(panel.locator('[data-version-label]')).toHaveText('v0')
  await expect(panel.getByText('检验对象：每种形状、每个标记与每种按法各有一处。')).toBeVisible()
  // 正文是描述切好的原文（design-direction 的“说明有结构：切一次，原样交出”）：折行照源码，记号照留。
  await expect(panel.locator('[data-explanation]')).toHaveText(
    '摘要之后的这一段是类说明的正文：检查器的面板头在摘要下面写出它，\n原文照留，``water`` 这样的记号也在。',
  )
  await panel.getByRole('button', { name: '折叠' }).click()
  await expect(panel.locator('[data-explanation]')).toHaveCount(0)
  // 折叠的卡片另有一份看不见的面板头，所以取看得见的第一处。
  await expect(
    panel.getByText('检验对象：每种形状、每个标记与每种按法各有一处。').first(),
  ).toBeVisible()
})

test('展签说出来历：悬停或键盘聚焦时，浮出声明处说过的话与它由表里哪一项画出', async ({ page }) => {
  const panel = await openObject(page, 'probe-1')
  // 一行里第一个能聚焦的就是展签；留存的标记与值里能聚焦的件都在它后面。
  const label = (field: string) => panel.locator(`[data-field="${field}"] [tabindex="0"]`).first()
  const told = (field: string) =>
    page.getByRole('tooltip').filter({ has: page.locator(`[data-provenance="${field}"]`) })

  await label('moisture').hover()
  // 声明处的话与 help(probe) 的那一行逐字相同。
  await expect(told('moisture')).toContainText('moisture（土壤湿度）')
  await expect(told('moisture')).toContainText('0 ≤ moisture ≤ 100；单位 %')
  await expect(told('moisture')).toContainText('由 range 画出')
  await page.mouse.move(0, 0)

  // 朴素的数：说出缺的是哪一句。键盘走到展签上也一样浮出。
  await label('bare').focus()
  await expect(told('bare')).toContainText('没有标记')
  await expect(told('bare')).toContainText('由 number 画出')

  await label('mode').focus()
  await expect(told('mode')).toContainText("Mode；取值 'auto' 自动（按湿度自己浇）")
  await expect(told('mode')).toContainText('由 controls.choice 画出（设值器 set_mode）')
})

test('命令按钮也说出来历：参数的话、改动的字段与由 controls 里哪一项画出；不可用的原因在最后', async ({
  page,
}) => {
  const panel = await openObject(page, 'probe-1')
  const button = (command: string) =>
    panel.locator(`[data-command="${command}"]`).getByRole('button').first()
  const told = (command: string) =>
    page.getByRole('tooltip').filter({ has: page.locator(`[data-provenance="${command}"]`) })

  await button('water').hover()
  // 与 help(probe.water) 的“取值约束”那一行、改动那一句逐字相同；页面读的解释里没有 :param，参数行带着解释。
  await expect(told('water')).toContainText('ml（浇水量）: 每次浇多少。10 ≤ ml ≤ 500；单位 ml')
  await expect(told('water')).toContainText('这条命令只改动 moisture。')
  await expect(told('water')).toContainText('由 controls.form 画出')
  // 读屏器读到同一段来历：按钮的 aria-describedby 指向常驻的那一份。
  await expect(button('water')).toHaveAccessibleDescription(
    /这条命令只改动 moisture。由 controls\.form 画出$/,
  )
  await page.mouse.move(0, 0)

  // 键盘走到不可用的按钮上（harvest 站在 harvested 那一行，按 Tab 走到底部命令条的 prune）：来历之后写着守卫的原因。
  await button('harvest').focus()
  await page.keyboard.press('Tab')
  await expect(button('prune')).toBeFocused()
  await expect(told('prune')).toContainText('由 controls.action 画出')
  await expect(told('prune')).toContainText('此刻不可用：还没长到要修剪的时候')
  await expect(button('prune')).toHaveAccessibleDescription(
    /^还没长到要修剪的时候 prune。.*由 controls\.action 画出$/,
  )
})

test('折叠、关闭一块面板，别的面板不换列、不横向挪位；别的列里的逐像素不动', async ({ page }) => {
  // 1440 宽放得下两列：counter-1 去第一列，probe-1 去空着的第二列，counter-2 去当时更矮的第一列。
  await openObject(page, 'counter-1')
  await openObject(page, 'probe-1')
  await openObject(page, 'counter-2')
  await expect(page.locator('[data-columns]')).toHaveAttribute('data-columns', '2')
  const before = await layout(page, ['counter-1', 'probe-1', 'counter-2'])
  expect([
    before['counter-1'].column,
    before['probe-1'].column,
    before['counter-2'].column,
  ]).toEqual(['0', '1', '0'])

  await page.locator('[data-panel="probe-1"]').getByRole('button', { name: '折叠' }).click()
  await expect(page.locator('[data-panel="probe-1"]')).toHaveAttribute('data-status', 'paused')
  expect(await layout(page, ['counter-1', 'counter-2'])).toEqual({
    'counter-1': before['counter-1'],
    'counter-2': before['counter-2'],
  })

  const collapsed = await layout(page, ['probe-1'])
  await page
    .locator('[data-panel="counter-1"]')
    .getByRole('button', { name: '关闭counter-1' })
    .click()
  await expect(page.locator('[data-panel="counter-1"]')).toHaveCount(0)
  const after = await layout(page, ['probe-1', 'counter-2'])
  // 另一列的 probe-1 逐像素不动；同一列下面的 counter-2 留在这一列、横向不动，只往上收（一列各自往下长）。
  expect(after['probe-1']).toEqual(collapsed['probe-1'])
  expect(after['counter-2'].column).toBe('0')
  expect(after['counter-2'].box?.x).toBe(before['counter-2'].box?.x)
  expect(after['counter-2'].box?.width).toBe(before['counter-2'].box?.width)
})

test('打开的面板写在地址里：刷新不丢，带地址直接打开', async ({ page }) => {
  await openObject(page, 'counter-1')
  await openObject(page, 'probe-1')
  await expect(page).toHaveURL(/#\/objects\?open=counter-1&open=probe-1&cols=0%2C1$/)
  const before = await layout(page, ['counter-1', 'probe-1'])
  await page.reload()
  await expect(page.locator('[data-panel="probe-1"]')).toHaveAttribute('data-status', 'live')
  expect(await layout(page, ['counter-1', 'probe-1'])).toEqual(before)

  // 宿主印出的地址只写身份，列由页面分。
  await page.goto('/#/objects?open=probe-1')
  await expect(page.locator('[data-panel="probe-1"]')).toHaveAttribute('data-status', 'live')
  await expect(page.locator('[data-panel="counter-1"]')).toHaveCount(0)
  await expect(
    page
      .getByRole('navigation', { name: '对象', exact: true })
      .getByRole('button', { name: /^probe-1/ }),
  ).toHaveAttribute('aria-pressed', 'true')
})

test('窄屏一列，目录在抽屉里；按下一个对象，抽屉收起、面板就在眼前', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByText('在侧栏的对象列表里选一个对象，打开它的面板。')).toBeVisible()
  await page.getByRole('button', { name: '打开侧栏' }).click()
  await page
    .getByRole('navigation', { name: '对象', exact: true })
    .getByRole('button', { name: /^counter-1/ })
    .click()
  await expect(page.getByRole('navigation', { name: '对象', exact: true })).toBeHidden()
  await expect(page.locator('[data-panel="counter-1"]')).toBeInViewport()
  await expect(page.locator('[data-columns]')).toHaveAttribute('data-columns', '1')
})

test('宽表格在自己的滚动区里横向滚动，长名字的按钮在面板里截断：页面不横向溢出，面板不出视口；表格放不下时那块区域可聚焦、有名字', async ({
  page,
}) => {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#/objects?open=counter-1&open=probe-1')
    const panel = page.locator('[data-panel="probe-1"]')
    await expect(panel).toHaveAttribute('data-status', 'live')
    expect(
      await page.locator('html').evaluate((html) => html.scrollWidth <= html.clientWidth),
      `${width}px 下页面横向溢出`,
    ).toBe(true)
    const box = await panel.boundingBox()
    expect(box!.x + box!.width, `${width}px 下面板伸出视口`).toBeLessThanOrEqual(width)
    // 条目六列加一列键：真放不下时才是一块可聚焦、有名字的滚动区，放得下时不多一个 Tab 停顿。
    const tasks = panel.locator('[data-field="tasks"] [data-scroll-region]')
    const overflowing = await tasks.evaluate((element) => element.scrollWidth > element.clientWidth)
    if (width === 390) expect(overflowing, '390px 下条目表格应当放不下').toBe(true)
    if (overflowing) {
      await expect(tasks).toHaveAttribute('role', 'region')
      await expect(tasks).toHaveAccessibleName('条目')
      await tasks.focus()
      await expect(tasks).toBeFocused()
    } else {
      await expect(tasks).not.toHaveAttribute('tabindex')
    }
  }
  // 两列的“做了啥”在宽屏放得下：不是滚动区，不多一个 Tab 停顿。
  await page.setViewportSize({ width: 1440, height: 900 })
  await expect(
    page.locator('[data-panel="probe-1"] [data-field="timeline"] [data-scroll-region]'),
  ).not.toHaveAttribute('tabindex')
})

test('单元格里的文字照实分行、留着空格，键那一列的表头是键的标题；时刻照页面声明的语言写', async ({
  page,
}) => {
  await page.goto('/#/objects?open=probe-1')
  const panel = page.locator('[data-panel="probe-1"]')
  await expect(panel).toHaveAttribute('data-status', 'live')
  // 映射的键也是值：键那一列的表头是键的标题。
  await expect(panel.locator('[data-field="tasks"] th').first()).toHaveText('编号')
  const result = panel.locator('[data-field="tasks"] td').filter({ hasText: '买了两袋' })
  expect(await result.innerText()).toBe('买了两袋\n顺便买了缓释肥')
  // 空格也是原样的一部分：行首的缩进照实留着，不被并掉。
  const indented = panel.locator('[data-field="tasks"] td').filter({ hasText: '底下垫了一层陶粒' })
  expect(await indented.innerText()).toBe('换好了：\n    底下垫了一层陶粒')
  await expect(panel.locator('[data-field="started"] time')).toHaveText(/^2026年11月1[34]日/)
})

test('调用 add 后显示新值，再用 reset 归零', async ({ page }) => {
  const panel = await openCounter(page)
  await panel.locator('[data-command="add"]').getByRole('button').click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('#parameter-amount').fill('7')
  await dialog.locator('button[type="submit"]').click()
  await expect(dialog).not.toBeVisible()
  const value = panel.locator('[data-field="value"]')
  await expect(value).toHaveText('value7')
  await panel.locator('[data-command="reset"]').getByRole('button').click()
  await expect(value).toHaveText('value0')
})

test('命令交回的值写在面板底部的回执里；回执出现前后，别的按钮不动', async ({ page }) => {
  const panel = await openCounter(page)
  const add = panel.locator('[data-command="add"]').getByRole('button')
  const reset = panel.locator('[data-command="reset"]').getByRole('button')
  const receipt = panel.locator('[data-receipt]')
  const before = {
    add: await add.boundingBox(),
    reset: await reset.boundingBox(),
    receipt: await receipt.boundingBox(),
  }
  await add.click()
  const form = page.getByRole('dialog')
  await form.locator('#parameter-amount').fill('7')
  await form.locator('button[type="submit"]').click()
  await expect(form).not.toBeVisible()
  await expect(receipt).toContainText('7')
  // 回执一直占着这一行：写进内容以后，它与命令条里的按钮逐像素留在原处。
  expect({
    add: await add.boundingBox(),
    reset: await reset.boundingBox(),
    receipt: await receipt.boundingBox(),
  }).toEqual(before)
  await reset.click()
  await expect(receipt).toContainText('完成')
  expect(await add.boundingBox()).toEqual(before.add)
})

/** 1440 宽两列里依次打开 counter-1、probe-1、counter-2：probe-1 去空着的第二列，counter-2 去更矮的第一列。 */
async function openThreeAcrossTwoColumns(page: Page) {
  await openObject(page, 'counter-1')
  const probe = await openObject(page, 'probe-1')
  await openObject(page, 'counter-2')
  await expect(page).toHaveURL(/cols=0%2C1%2C0$/)
  return probe
}

/** 改窗口宽度，等地址写下这个宽度下的列：等的是持久的事实，不等时间。 */
async function resizeTo(page: Page, width: number, cols: RegExp) {
  await page.setViewportSize({ width, height: 1000 })
  await expect(page).toHaveURL(cols)
}

async function collapse(panel: Locator) {
  await panel.getByRole('button', { name: '折叠' }).click()
  await expect(panel).toHaveAttribute('data-status', 'paused')
}

test('列数变了，挪了列的面板还是那一块：写到一半的参数、焦点、折叠与暂停都在，不重新取描述', async ({
  page,
}) => {
  const described: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname.endsWith('/object/descriptor'))
      described.push(url.searchParams.get('object_id') ?? '')
  })
  const probe = await openThreeAcrossTwoColumns(page)
  const said = probe.getByRole('textbox', { name: '一句话' })
  await said.fill('写到一半')
  await said.focus()
  described.length = 0

  // 窗口窄到一列：probe-1 从第二列挪进第一列。
  await resizeTo(page, 1300, /cols=0%2C0%2C0$/)
  await expect(said).toHaveValue('写到一半')
  await expect(said).toBeFocused()

  // 在一列里折叠它，再放宽到两列：放宽以后各块落在哪一列由重排的规矩定，这里只要 probe-1 确实挪回了第二列，
  // 仍是折叠、仍暂停着。
  await collapse(probe)
  await resizeTo(page, 1440, /cols=0%2C1%2C\d$/)
  await expect(probe.getByRole('button', { name: '展开' })).toBeVisible()
  await expect(probe).toHaveAttribute('data-status', 'paused')
  expect(described, '挪列的面板又取了一次描述：它被卸载重建过').toEqual([])
})

test('窗口窄下去又宽回来，面板回到变窄之前的列：中间折叠了一块也一样', async ({ page }) => {
  const probe = await openThreeAcrossTwoColumns(page)
  await resizeTo(page, 1300, /cols=0%2C0%2C0$/)
  // 一列时折叠 probe-1：它变矮了，但这是旁边的动作，不该改变放宽以后谁在哪一列。
  await collapse(probe)
  await resizeTo(page, 1440, /cols=0%2C1%2C0$/)
})

test('折叠只是收起：写到一半的参数展开时还在', async ({ page }) => {
  const probe = await openObject(page, 'probe-1')
  const said = probe.getByRole('textbox', { name: '一句话' })
  await said.fill('写到一半')
  await collapse(probe)
  await probe.getByRole('button', { name: '展开' }).click()
  await expect(probe).toHaveAttribute('data-status', 'live')
  await expect(said).toHaveValue('写到一半')
})

/** 一个元素此刻有几行高：它的高度除以它的行高。 */
async function linesOf(element: Locator) {
  return element.evaluate(
    (node) =>
      node.getBoundingClientRect().height /
      parseFloat(node.ownerDocument.defaultView!.getComputedStyle(node).lineHeight),
  )
}

test('单元格是一扇窗：很长的短文字至多三行高，点开在浮层里看全，Esc 回到它', async ({ page }) => {
  const probe = await openObject(page, 'probe-1')
  const window = probe
    .locator('[data-field="tasks"] td')
    .filter({ hasText: '第 1 页' })
    .getByRole('button')
  expect(await linesOf(window), '这一格至多三行高').toBeLessThanOrEqual(3.05)
  await window.click()
  // 浮层是一块声明过的滚动区：打开时焦点落在它上面，键盘滚得动；它不越出视口。
  const whole = page.getByRole('region', { name: '结果' })
  await expect(whole).toBeFocused()
  await expect(whole).toContainText('第 40 页：没有陶粒')
  const shown = (await whole.boundingBox())!
  expect(shown.y + shown.height).toBeLessThanOrEqual(page.viewportSize()!.height)
  await page.keyboard.press('Escape')
  await expect(window).toBeFocused()
})

test('回执也是一扇窗：很长的返回值一行高，点开看全', async ({ page }) => {
  const probe = await openObject(page, 'probe-1')
  await probe.locator('[data-command="recite"]').getByRole('button').click()
  const window = probe.locator('[data-receipt]').getByRole('button')
  await expect(window).toContainText('第 1 行')
  expect(await linesOf(window), '回执一行高').toBeLessThanOrEqual(1.05)
  await window.click()
  await expect(page.getByRole('region', { name: '完整的值' })).toContainText('第 40 行')
})

/**
 * 写着这段字的最里层元素看上去偏红还是偏绿、多粗。Tailwind 4 的调色板是 oklch，算出的颜色照写 oklch(…)：画到一个像素的
 * 画布上读回 sRGB，再看三个分量里哪一个明显最大。
 */
async function lookOf(scope: Locator, text: string) {
  return scope.evaluate((root, text) => {
    const leaf = [...root.querySelectorAll('span')].find(
      (node) => node.children.length === 0 && node.textContent!.includes(text),
    )!
    const style = leaf.ownerDocument.defaultView!.getComputedStyle(leaf)
    const pixel = leaf.ownerDocument
      .createElement('canvas')
      .getContext('2d', { willReadFrequently: true })!
    pixel.fillStyle = style.color
    pixel.fillRect(0, 0, 1, 1)
    const [r, g, b] = pixel.getImageData(0, 0, 1, 1).data
    const hue = r > g + 40 && r > b + 40 ? 'red' : g > r + 40 && g > b + 20 ? 'green' : 'other'
    return { color: style.color, hue, weight: Number(style.fontWeight) }
  }, text)
}

test('标了 ansi 的终端输出照程序自己的颜色画：颜色跨行，转义不露字面，清行之后重写的字还在；单元格里那一行也带颜色', async ({
  page,
}) => {
  const probe = await openObject(page, 'probe-1')
  const run = probe.locator('[data-field="test_run"]')
  await expect(run).toContainText('collected 3 items')
  for (const literal of ['[31m', '[0m', '[2K']) await expect(run).not.toContainText(literal)
  // 回车之后写下的字盖掉这一行原来的：进度覆盖自己。
  await expect(run).not.toContainText('collecting 1 item')
  // 一段红色跨过两行：第二行没有自己的转义，照样是红的。
  const first = await lookOf(run, 'assert 200 == 150')
  const second = await lookOf(run, 'where 200 = water')
  expect(first.hue, first.color).toBe('red')
  expect(second.color).toBe(first.color)
  const failed = await lookOf(run, 'FAILED')
  expect(failed.hue).toBe('red')
  expect(failed.weight).toBeGreaterThanOrEqual(600)
  // 单元格：一行高的窗里画开头那一行有字的，带着颜色；还有下文时是点得开的按钮，一行的不是。
  const shelf = probe.locator('[data-field="checks"] tr').filter({ hasText: 'shelf' })
  await expect(shelf).not.toContainText('[31m')
  expect((await lookOf(shelf, 'FAILED')).hue).toBe('red')
  await expect(shelf.getByRole('button')).toHaveCount(1)
  const soil = probe.locator('[data-field="checks"] tr').filter({ hasText: 'soil' })
  expect((await lookOf(soil, '3 passed')).hue).toBe('green')
  await expect(soil.getByRole('button')).toHaveCount(0)
})

test('设置页的地址带着是哪一组：直接打开就到那一组，地址不被改掉', async ({ page }) => {
  await page.goto('/#/settings?section=motion')
  await expect(page.locator('[data-slot="page-outline"] [aria-current]')).toHaveText('动效')
  await expect(page).toHaveURL(/#\/settings\?section=motion$/)
})
