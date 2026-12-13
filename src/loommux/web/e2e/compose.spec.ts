/*
 * Kernel 详情页最下面写一格的地方（src/pages/kernels/$id/compose.tsx）。每条测试有自己的守护进程（e2e/fixtures.ts）。
 */
import { hold, kernel, submit } from './api.ts'
import { expect, test } from './fixtures.ts'
import { addressOf, busy, GATE, on, open, send } from './kernel-page.ts'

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
  await editor.press('Control+Enter')
  await expect(said).toContainText('正在执行')
  // 那一格跑完，拒收的原因没有了，那句话也跟着走。
  await open(request, id)
  await expect(said).toHaveText('Ctrl + Enter 运行')
})

test('交出去的一格还没有回答时接着打字：打的留着；没有交成，两段都在', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '接着打')
  let gate = hold()
  let cut = false
  await page.route('**/commands', async (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    if (name !== 'submit') return route.continue()
    await gate.opened
    await (cut ? route.abort() : route.continue())
  })
  await page.goto(addressOf(id))
  const { editor, run, cell, said } = on(page)
  await editor.fill("print('先交的')")
  await editor.press('Control+Enter')
  await editor.pressSequentially('second = 2')
  gate.release()
  await expect(cell(1)).toContainText('先交的')
  await expect(editor).toHaveText('second = 2')
  // 那一格出现在列表里时，它也许还在跑，交它的回答也许还没到：这时再交的不收。
  await expect(run).not.toHaveAttribute('aria-disabled')

  gate = hold()
  cut = true
  await editor.press('Control+Enter')
  await editor.pressSequentially('third = 3')
  gate.release()
  await expect(editor.locator('.cm-line')).toHaveText(['second = 2', 'third = 3'])
  // 字还回编辑器以后再看：还字不是人在接着改，那句话不该跟着没了。
  await expect(said).toContainText('没有收到命令的回答')
})
