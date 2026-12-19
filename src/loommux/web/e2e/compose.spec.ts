/*
 * Kernel 详情页最下面写一格的地方（src/pages/kernels/$id/compose.tsx）。kernel 由每条用例的世界给（e2e/test.ts 的 keeper）；忙着时
 * 守护者拒收、看一眼真的执行，要真守护者才证明得了，在 e2e-daemon/kernel.spec.ts。
 */
import { on, addressOf } from './kernel-page.ts'
import { expect, hold, test } from './test.ts'

test('交出去的一格还没有回答时接着打字：打的留着；没有交成，两段都在', async ({ page, keeper }) => {
  const kernel = keeper.kernel('接着打')
  let gate = hold()
  let cut = false
  await page.route('**/commands', async (route) => {
    const { name } = route.request().postDataJSON() as { name?: string }
    if (name !== 'submit') return route.fallback()
    await gate.opened
    await (cut ? route.abort() : route.fallback())
  })
  await page.goto(addressOf(kernel.id))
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
