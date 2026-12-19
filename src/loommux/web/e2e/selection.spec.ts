/// <reference lib="dom" />
/*
 * Kernel 列表里勾几台（docs/explanation/pages.rst 的“Kernel 列表”）。选中条与勾怎样画、怎样点，showhouse 有它们自己的测试；这里看的
 * 是勾着的是哪几台。收的又是哪几台、守护者重启以后同一个号是另一台，要真守护者才证明得了，在 e2e-daemon/kernels.spec.ts。
 */
import { all, ask, bar, confirmOf, rowOf, tick } from './locate.ts'
import { expect, test } from './test.ts'

test('换了搜索词，先前勾的仍算在内；全选只勾眼前的；取消就都不算了', async ({ page, keeper }) => {
  const first = keeper.kernel('甲').id
  const second = keeper.kernel('乙').id
  const third = keeper.kernel('丙').id
  await page.goto('/#/kernels')
  const search = page.getByRole('searchbox')
  await search.fill('甲')
  await expect(rowOf(page, second)).toHaveCount(0)
  await all(page).click()
  await search.fill('乙')
  await expect(rowOf(page, second)).toBeVisible()
  await tick(page, second).click()
  await expect(bar(page)).toContainText('已选 2 台')
  await search.fill('')
  await expect(tick(page, first)).toBeChecked()
  await expect(tick(page, third)).not.toBeChecked()
  await bar(page).getByRole('button', { name: '取消选择' }).click()
  await expect(bar(page)).toHaveCount(0)
  await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(0)
})

test('手机宽度：勾得着，名单放得下，横向不溢出', async ({ page, keeper }) => {
  const { id } = keeper.kernel('一句写得很长很长的描述，说清楚这一台此后在做什么，长到一行放不下')
  await page.setViewportSize({ width: 375, height: 667 })
  await page.goto('/#/kernels')
  await tick(page, id).click()
  await expect(bar(page)).toBeInViewport({ ratio: 1 })
  await ask(page)
  const { dialog } = confirmOf(page)
  await expect(dialog).toBeInViewport({ ratio: 1 })
  for (const box of [dialog, dialog.getByRole('list'), page.locator('main')])
    expect(await box.evaluate((node) => node.scrollWidth - node.clientWidth)).toBe(0)
})
