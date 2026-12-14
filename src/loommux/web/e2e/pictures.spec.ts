/// <reference lib="dom" />
/*
 * 看图：一格 display 的图画在页面上，与前后的字按先后（docs/explanation/output.rst 的“取：各扇门各取所需”）。
 */
import { expect, test } from './fixtures.ts'

import { kernel, submit } from './api.ts'
import { addressOf, GATE, on, open, send } from './kernel-page.ts'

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

for (const [when, hold] of [
  ['写完了的', ''],
  ['还在长的', GATE],
] as const)
  test(`${when}长输出里夹着一张高的图：从末尾往上翻过它，眼前的行不跳`, async ({
    page,
    request,
  }) => {
    const id = await kernel(request, 'tall')
    const source = [
      'from PIL import Image',
      "for i in range(200): print('上', i)",
      "display(Image.new('RGB', (300, 700), 'red'))",
      "for i in range(200): print('下', i)",
      hold,
    ].join('\n')
    await send(request, id, 'submit', source)
    await page.goto(addressOf(id))
    const { original, cell } = on(page)
    await expect(cell(1)).toContainText(hold === '' ? '成功' : '执行中')
    await original.focus()
    await page.keyboard.press('End')
    await expect(original.getByText('下 199', { exact: true })).toBeInViewport()
    for (let step = 0; step < 70; step += 1) {
      const moved = await original.evaluate(async (node) => {
        const frame = () => new Promise(requestAnimationFrame)
        const { top, bottom } = node.getBoundingClientRect()
        const seen = [...node.querySelectorAll('[data-index]')].find((row) => {
          const box = row.getBoundingClientRect()
          return box.bottom > top && box.top < bottom
        })!
        const before = seen.getBoundingClientRect().top
        const from = node.scrollTop
        node.scrollBy(0, -150)
        await frame()
        await frame()
        // 到了顶上滚不满 150。
        return seen.getBoundingClientRect().top - before - Math.min(150, from)
      })
      expect(Math.abs(moved)).toBeLessThanOrEqual(1)
    }
    await expect(original.getByText('上 0', { exact: true })).toBeVisible()
    if (hold !== '') await open(request, id)
  })
