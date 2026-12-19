/// <reference lib="dom" />
/*
 * 看图：一格 display 的图画在页面上，与前后的字按先后（docs/explanation/output.rst 的“取：各扇门各取所需”）。kernel 由每条用例的
 * 世界给（e2e/test.ts 的 keeper）；图经真的出图写法存进历史、翻回来还在原处，要真守护者才证明得了，在 e2e-daemon/kernel.spec.ts。
 */
import { addressOf, on } from './kernel-page.ts'
import { picture } from './keeper.ts'
import { TALL_PNG } from './tall-picture.ts'
import { expect, test } from './test.ts'

const lines = (prefix: string) => Array.from({ length: 200 }, (_, i) => `${prefix} ${i}\n`).join('')

for (const [when, finished] of [
  ['写完了的', true],
  ['还在长的', false],
] as const)
  test(`${when}长输出里夹着一张高的图：从末尾往上翻过它，眼前的行不跳`, async ({
    page,
    keeper,
  }) => {
    const kernel = keeper.kernel('tall')
    kernel.begin("display(Image.new('RGB', (300, 700), 'red'))", [
      lines('上'),
      picture(TALL_PNG, '<PIL.Image.Image image mode=RGB size=300x700>'),
      lines('下'),
    ])
    if (finished) kernel.end()
    await page.goto(addressOf(kernel.id))
    const { original, cell } = on(page)
    await expect(cell(1)).toContainText(finished ? '成功' : '执行中')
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
  })
