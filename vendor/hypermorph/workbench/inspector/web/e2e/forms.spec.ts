import { expect, openObject, test } from './fixture.ts'

/*
 * 命令的表单（docs/explanation/ui-projection.rst 的“表单”一节、matching/defaults.rst 的“填的默认”）：什么时候说值不对、
 * 必填怎样事先标出、报错落在哪里，以及标了文法的参数用代码编辑器。检验对象 probe-1 的 say 是面板上唯一单行必填的输入框，
 * run_code 的代码必填、在浮出的表单里，water 的浇水量有默认值、要在 10 到 500 之间。
 */

test.beforeEach(async ({ page }) => {
  await page.goto('/')
})

test('路过一个必填的框不说话：名字旁有星号；写了值离开才检查，改对就收起', async ({ page }) => {
  const probe = await openObject(page, 'probe-1')
  // 面板上的单行输入框（say 的唯一参数）：点进去、什么都不写就离开。
  const said = probe.getByRole('textbox', { name: '一句话' })
  await said.click()
  await said.press('Tab')
  await expect(said).not.toHaveAttribute('aria-invalid')
  await expect(probe.getByText('必须填写')).toHaveCount(0)

  // 浮出的表单：必填的代码名字旁有星号（读屏不念，名字照旧是“代码”）；点进去再离开，也不说话。
  await probe.locator('[data-command="run_code"]').getByRole('button').click()
  const form = page.locator('[data-form="run_code"]')
  await expect(form.locator('#parameter-code-label')).toContainText('*')
  const editor = form.getByRole('textbox', { name: '代码' })
  await editor.click()
  await page.keyboard.press('Tab')
  await expect(editor).not.toHaveAttribute('aria-invalid')
  await expect(form.getByText('必须填写')).toHaveCount(0)
  await page.keyboard.press('Escape')

  // 写了一个给错的值，离开就说哪里不对；改对的那一下就收起。带默认值的浇水量不是必填，名字旁没有星号。
  await probe.locator('[data-command="water"]').getByRole('button').click()
  const water = page.locator('[data-form="water"]')
  await expect(water.locator('#parameter-ml-label')).not.toContainText('*')
  const ml = water.locator('#parameter-ml')
  await ml.fill('5')
  await ml.press('Tab')
  await expect(water.getByText('不能小于 10')).toBeVisible()
  await expect(ml).toHaveAttribute('aria-invalid', 'true')
  await ml.fill('50')
  await expect(water.getByText('不能小于 10')).toHaveCount(0)
  await expect(ml).not.toHaveAttribute('aria-invalid')
})

test('交的时候还没填，才把没填的亮出来：说“必须填写”，焦点落在那一项', async ({ page }) => {
  const probe = await openObject(page, 'probe-1')
  await probe.locator('[data-command="run_code"]').getByRole('button').click()
  const form = page.locator('[data-form="run_code"]')
  await form.locator('button[type="submit"]').click()
  const editor = form.getByRole('textbox', { name: '代码' })
  await expect(form.getByText('必须填写')).toBeVisible()
  await expect(editor).toHaveAttribute('aria-invalid', 'true')
  await expect(editor).toBeFocused()
  await page.keyboard.press('Escape')

  // 面板上的单行输入框：有回执时，没发出去的报错不进回执，所以它要写在输入框旁边。
  const said = probe.getByRole('textbox', { name: '一句话' })
  await probe.locator('[data-form="say"] button[type="submit"]').click()
  await expect(probe.locator('[data-form="say"]').getByText('必须填写')).toBeVisible()
  await expect(said).toHaveAttribute('aria-invalid', 'true')
  await expect(said).toBeFocused()
  await said.fill('你好')
  await expect(probe.locator('[data-form="say"]').getByText('必须填写')).toHaveCount(0)
})

test('写错了直接按提交：说出哪里不对时什么都不挪，这一下照样是提交，焦点落在那一项（#109）', async ({
  page,
}) => {
  const probe = await openObject(page, 'probe-1')
  await probe.locator('[data-command="water"]').getByRole('button').click()
  const water = page.locator('[data-form="water"]')
  const ml = water.locator('#parameter-ml')
  const submit = water.locator('button[type="submit"]')
  // 浮层打开时有一段缩放的动画：等它走完再量，量的才是按钮停住的位置。
  await water.evaluate((node) =>
    Promise.all(
      node
        .getAnimations({ subtree: true })
        .map((animation: { finished: Promise<unknown> }) => animation.finished),
    ),
  )
  const before = await submit.boundingBox()
  await ml.fill('5')
  // 不先离开输入框：按下提交的那一下，离开时的检查说出“不能小于 10”，按钮不能因此挪开。
  await submit.click()
  await expect(water.getByText('不能小于 10')).toBeVisible()
  expect(await submit.boundingBox()).toEqual(before)
  // 只有提交会把焦点交给出错的那一项：焦点在这里，说明这一下按到了。
  await expect(ml).toBeFocused()
})

test('标了文法的参数用代码编辑器：回车照文法缩进，Tab 走到下一项，Ctrl/⌘+Enter 提交', async ({
  page,
}) => {
  const probe = await openObject(page, 'probe-1')
  await probe.locator('[data-command="run_code"]').getByRole('button').click()
  // 编辑区是一块 contenteditable：名字经 aria-labelledby 指向参数的标签。
  const editor = page.locator('[data-form="run_code"]').getByRole('textbox', { name: '代码' })
  await expect(editor).toHaveAttribute('contenteditable', 'true')
  await editor.click()
  await page.keyboard.type('def f():')
  await page.keyboard.press('Enter')
  await page.keyboard.type('return 1')
  expect(await editor.innerText()).toBe('def f():\n    return 1')
  // Tab 不截获：焦点照常移到表单的下一项。
  await page.keyboard.press('Tab')
  await expect(editor).not.toBeFocused()
  await editor.focus()
  await page.keyboard.press('ControlOrMeta+Enter')
  await expect(probe.locator('[data-receipt]')).toContainText('跑了 2 行')
})
