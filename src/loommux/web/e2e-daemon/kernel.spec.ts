/// <reference lib="dom" />
/*
 * Kernel 详情页上要守护者真的那样做才证明得了的几条：中断、重启与回收，忙着时拒收一格，交出去的一格真的执行，Agent 读到的那一页
 * 与门交回的逐字相同，图经真的出图写法存进历史（docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）。
 * 每条测试有自己的守护进程（e2e-daemon/test.ts）。
 */
import { addressOf, on } from '../e2e/kernel-page.ts'

import { kernel, state, submit } from './api.ts'
import { busy, GATE, open, send } from './kernel.ts'
import { expect, test } from './test.ts'

test('Agent 读到的：与门交回的逐字相同，换一格视图留着，省略了的说出来，刷新回到同一格', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '两种看法')
  const ask = async (source: string) =>
    (await request.post(`/kernels/${id}/cell`, { data: { source } })).text()
  const short = await ask("print('\\x1b[32m绿\\x1b[0m')")
  const long = await ask("for i in range(3000): print(i, 'y' * 50)")
  expect(long).toContain('输出已省略')

  await page.goto(addressOf(id, '?cell=1'))
  const { rows, original, agent, toAgent, cell } = on(page)
  await expect(original).toHaveText(/^绿\s*$/)
  await toAgent.click()
  // textContent 不折叠空白：比的是逐字。
  await expect.poll(() => agent.evaluate((node) => node.textContent)).toBe(short)
  await rows.nth(1).click()
  await expect.poll(() => agent.evaluate((node) => node.textContent)).toBe(long)
  await expect(cell(2)).toContainText('太长，已省略')
  await expect(page).toHaveURL(/\?cell=2&view=agent$/)
  await page.reload()
  await expect(cell(2)).toBeVisible()
  await expect.poll(() => agent.evaluate((node) => node.textContent)).toBe(long)
  await page.getByRole('button', { name: '原文' }).click()
  await expect(original).toContainText('y'.repeat(50))
})

test('页头：中断只在执行时按得了；重启以后格子从头数，原来那一格说没有；回收以后说没有这台', async ({
  page,
  request,
}) => {
  const id = await kernel(request, '生灭')
  await submit(request, id, 1, "print('上一生')")
  await submit(request, id, 2, 'x = 1')
  await page.goto(addressOf(id))
  const { rows, cell, original } = on(page)
  const interrupt = page.getByRole('button', { name: '中断' })
  const more = page.getByRole('button', { name: '更多' })
  await expect(rows).toHaveCount(2)
  await expect(interrupt).toHaveAttribute('aria-disabled', 'true')
  await send(request, id, 'submit', GATE)
  await busy(request, id)
  const before = await interrupt.boundingBox()
  await interrupt.click()
  await expect(cell(3)).toContainText('KeyboardInterrupt')
  await expect(interrupt).toHaveAttribute('aria-disabled', 'true')
  expect(await interrupt.boundingBox()).toEqual(before)

  await more.click()
  await page.getByRole('menuitem', { name: '重启' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: '重启' }).click()
  await expect(page.getByText('还没有格子，在下面写一格')).toBeVisible({ timeout: 30_000 })
  await expect(rows).toHaveCount(0)
  await submit(request, id, 1, "print('这一生')")
  await expect(original).toContainText('这一生')
  await expect(rows).toHaveCount(1)
  await page.goto(addressOf(id, '?cell=2'))
  await expect(page.getByText('这一生没有第 2 格')).toBeVisible()
  await page.getByRole('link', { name: '看最新一格' }).click()
  await expect(original).toContainText('这一生')

  await more.click()
  await page.getByRole('menuitem', { name: '回收' }).click()
  const recycle = page.getByRole('alertdialog').getByRole('button', { name: '回收' })
  await expect(recycle).toBeVisible()
  // 打开确认以后有人用过它：被拒，焦点还在按钮上，再按一次照新的最后操作收。
  await send(request, id, 'look', '1')
  await expect.poll(async () => (await state(request, id)).glance?.status).toBe('ok')
  await recycle.click()
  await expect(page.getByRole('alertdialog').getByRole('alert')).toContainText('又被操作过')
  await expect(recycle).toBeFocused()
  await recycle.click()
  await expect(page.getByText(`没有 ${id} 号 kernel`)).toBeVisible({ timeout: 30_000 })
})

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
  await expect(said).toHaveText('跑完这一格才能运行下一格')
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
  await expect(said).toHaveText('跑完这一格才能运行下一格')
  // 那一格跑完，拒收的原因没有了，那句话也跟着走。
  await open(request, id)
  await expect(said).toHaveText('Ctrl + Enter 运行')
})

test('子 kernel 的号里有斜杠：在页面上交的一格、Agent 读到的那一页，都是那一台的', async ({
  page,
  request,
}) => {
  const child = await kernel(request, '跑测试', await kernel(request, '主刀'))
  await page.goto(`/#/kernels/${encodeURIComponent(child)}`)
  const editor = page.getByRole('form', { name: '写一格' }).getByRole('textbox')
  // 那一台自己说它是几号：守护者拉起它时把号写进它的环境。
  await editor.fill("import os; print('我是', os.environ['LOOMMUX_KERNEL'])")
  await editor.press('Control+Enter')
  await expect(on(page).original).toContainText(`我是 ${child}`)
  await page.getByRole('button', { name: 'Agent 读到的' }).click()
  await expect(page.getByRole('region', { name: 'Agent 读到的', exact: true })).toContainText(
    new RegExp(`Out\\[1\\] · .*我是 ${child}`, 's'),
  )
})

test('一格 display 的图画在详情页上，与前后的字按先后；翻回历史里的那一格，图还在原处', async ({
  page,
  request,
}) => {
  const id = await kernel(request, 'easel')
  // 先打印、再 display 一张 4×4 的红图、再打印：图在两段字中间（docs/explanation/output.rst）。出图照真实的写法用 PIL：
  // 它交给展示的图是 bytes，打包发出时才编成 base64；手写 base64 的 bundle 绕开了这条路，历史因此坏过（loommux#016）。
  const drawn = [
    'from PIL import Image',
    "print('before')",
    "display(Image.new('RGB', (4, 4), 'red'))",
    "print('after')",
  ].join('\n')
  await submit(request, id, 1, drawn)

  await page.goto(`/#/kernels/${id}`)
  const output = page.getByRole('region', { name: '原文', exact: true })
  // 图的名字取自它的 text/plain：PIL 写的是 <PIL.Image.Image image mode=RGB size=4x4>。
  const picture = output.getByRole('img', { name: /PIL\.Image\.Image/ })
  await expect(picture).toBeVisible()
  expect(
    await picture.evaluate((img: unknown) => (img as { naturalWidth: number }).naturalWidth),
  ).toBe(4)
  // 先后：字、图、字。终端那一页写的占位符不画出来，图就在它的位置上。
  const order = await output.evaluate((box: unknown) =>
    Array.from(
      (
        box as {
          querySelectorAll: (q: string) => ArrayLike<{
            textContent: string
            querySelector: (q: string) => unknown
          }>
        }
      ).querySelectorAll('[data-index]'),
      (node) => (node.querySelector('img') ? 'img' : node.textContent.trim()),
    ),
  )
  expect(order).toEqual(['before', 'img', 'after'])

  // 下一格把槽位换掉以后，翻回第 1 格，这时图取自历史：仍在两段字中间。
  await submit(request, id, 2, "print('next')")
  await expect(output).toContainText('next')
  await page.getByRole('navigation', { name: '格子' }).getByRole('link').first().click()
  await expect(output).toContainText('before')
  await expect(picture).toBeVisible()
})

test('守护进程重启以后，同一个号是另一台：原来那台的格子一行也不留', async ({
  page,
  request,
  daemon,
}) => {
  const id = await kernel(request, '原来的')
  for (const number of [1, 2, 3]) await submit(request, id, number, `old = ${number}`)
  await page.goto(addressOf(id))
  const { rows, cell } = on(page)
  await expect(rows).toHaveCount(3)
  await daemon.restart()
  expect(await kernel(request, '新来的')).toBe(id)
  await submit(request, id, 1, "print('新的')")
  await expect(page.locator('[data-header]')).toContainText('新来的', { timeout: 20_000 })
  await expect(rows).toHaveCount(1)
  await expect(cell(1)).toContainText('新的')
})
