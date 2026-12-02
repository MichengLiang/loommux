/*
 * 看图：一格 display 的图画在页面上，与前后的字按先后（docs/explanation/output.rst 的“取：各扇门各取所需”）。
 */
import { expect, test } from './fixtures.ts'

import { kernel, submit } from './api.ts'

test('一格 display 的图画在卡片上，与前后的字按先后；翻回历史里的那一格，图还在原处', async ({
  page,
  request,
}) => {
  const name = 'easel'
  await kernel(request, name)
  // 先打印、再 display 一张 4×4 的红图、再打印：图在两段字中间（docs/explanation/output.rst）。出图照真实的写法用 PIL：
  // 它交给展示的图是 bytes，打包发出时才编成 base64；手写 base64 的 bundle 绕开了这条路，历史因此坏过（kernel-wait#016）。
  const drawn = [
    'from PIL import Image',
    "print('before')",
    "display(Image.new('RGB', (4, 4), 'red'))",
    "print('after')",
  ].join('\n')
  await submit(request, name, 1, drawn)

  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: `kernel ${name}` })
  const output = card.getByRole('region', { name: '输出' })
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
          querySelectorAll: (q: string) => ArrayLike<{ tagName: string; textContent: string }>
        }
      ).querySelectorAll('pre, img'),
      (node) => (node.tagName === 'IMG' ? 'img' : node.textContent.trim()),
    ),
  )
  expect(order).toEqual(['before', 'img', 'after'])

  // 下一格把槽位换掉以后，从这一生的历史里翻回第 1 格：图仍在两段字中间。
  await submit(request, name, 2, "print('next')")
  await card.getByRole('button', { name: '历史' }).click()
  await card.getByRole('button', { name: '第 1 格' }).click()
  await expect(card.getByRole('heading', { name: /取自历史/ })).toBeVisible()
  await expect(
    card.getByRole('region', { name: '输出' }).getByRole('img', { name: /PIL\.Image\.Image/ }),
  ).toBeVisible()
})
