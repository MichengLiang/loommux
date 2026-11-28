import { expect, test, type APIRequestContext } from '@playwright/test'

const state = async (request: APIRequestContext, name: string) =>
  (await (await request.get(`/objects/${name}/snapshot`)).json()).state

test('Agent 视角原样显示门交回的那一页，原文整段在旁边；kernel 们一页写着 In [1]', async ({
  page,
  request,
}) => {
  const created = await request.post('/objects/daemon/commands/create', { data: { name: 'build' } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, 'build')).status, { timeout: 30_000 })
    .toBe('idle')

  await page.goto('/#/agent')
  await page.getByLabel('代码').fill("for i in range(4000): print(i, 'x' * 40)")
  await page.getByRole('button', { name: '交一格并等' }).click()
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('输出已省略', { timeout: 20_000 })
  await expect(read).toContainText(/In \[1\] · (\d+ ms|\d+\.\d s):/)
  // 那一页省略了输出，原文一侧仍是整段：kernel 对象上存的就是原文，上界只在交付那一页上。
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('4000 行')
  await expect(original).toContainText(`3999 ${'x'.repeat(40)}`)

  // 只换 hash 是同一个文档里换页：Agent 视角释放目录、kernel 们在同一次提交里再持有，名单要接着在（Hypermorph#136）。
  await page.goto('/#/kernels')
  const card = page.getByRole('article', { name: 'kernel build' })
  await expect(card.getByText('In [1]:')).toBeVisible()
  await expect(card.getByText('空闲')).toBeVisible()
})

test('看板写着最后操作；勾一个、确认，它带着看到的最后操作被回收，行随之消失；自动回收默认关', async ({
  page,
  request,
}) => {
  const created = await request.post('/objects/daemon/commands/create', { data: { name: 'stale' } })
  expect(created.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, 'stale')).status, { timeout: 30_000 })
    .toBe('idle')

  await page.goto('/#/kernels')
  await expect(page.getByRole('region', { name: '自动回收' })).toContainText('关')
  const board = page.getByRole('region', { name: '各 kernel' })
  await expect(board.getByRole('columnheader', { name: '最后操作' })).toBeVisible()
  const row = board.getByRole('row').filter({ hasText: 'stale' })
  await expect(row).toContainText('刚刚')

  await row.getByRole('checkbox', { name: '选中 stale' }).click()
  await board.getByRole('button', { name: '回收选中的（1）' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: '回收', exact: true }).click()
  await expect(board.getByRole('list', { name: '回收的结果' })).toContainText('stale：收了')
  await expect(board.getByRole('row').filter({ hasText: 'stale' })).toHaveCount(0, {
    timeout: 20_000,
  })
})
