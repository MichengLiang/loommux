import { expect, test } from './fixtures.ts'

import { kernel, submit } from './api.ts'
import { optionOf, rowOf } from './locate.ts'

test('Agent 视角原样显示门交回的那一页，原文整段在旁边；换到 Kernel 一页，名单还在', async ({
  page,
  request,
}) => {
  const build = await kernel(request, 'build')

  await page.goto('/#/agent')
  // 这个守护进程只有 build（1 号）一台 kernel；照样自己选，用例说的是“交给 build”，不靠页面在没有草稿时取目录里排第一的那个。
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, build).click()
  // 触发器上也写着描述：守护者重启以后同一个号可能是另一台，只看号认不出来。
  await expect(page.getByRole('combobox', { name: 'kernel' })).toContainText(`${build}build`)
  await page.getByLabel('代码').fill("for i in range(4000): print(i, 'x' * 40)")
  await page.getByRole('button', { name: '交一格并等' }).click()
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('输出已省略', { timeout: 20_000 })
  await expect(read).toContainText(/In \[1\] · (\d+ ms|\d+\.\d s):/)
  // 那一页省略了输出，原文一侧仍是整段：kernel 对象上存的就是原文，上界只在交付那一页上。
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('4000 行')
  await expect(original).toContainText(`3999 ${'x'.repeat(40)}`)

  // 只换 hash 是同一个文档里换页：Agent 视角释放目录、Kernel 一页在同一次提交里再持有，名单要接着在（Hypermorph#136）。
  await page.goto('/#/kernels')
  await expect(rowOf(page, build)).toContainText('空闲')
})

test('闹钟先响的那一页说在跑、给「接着等」；点它等到这一格跑完', async ({ page, request }) => {
  const id = await kernel(request, 'doorway')

  await page.goto('/#/agent')
  // 选择器里每一项写着它此刻的状态（只显示，能不能交由守卫说）。
  await page.getByRole('combobox', { name: 'kernel' }).click()
  const option = optionOf(page, id)
  await expect(option).toContainText('空闲')
  await option.click()

  /*
    记录线程写历史会慢一拍（Python 侧 observer/waiting.py 的 _recall 为同一件事短轮询）：把 history 的回答按住一会儿，让那个窗口
    稳定出现——槽位还认这一格时，原文一直在手上，不该等历史。
  */
  await page.route('**/commands', async (route) => {
    let asked = ''
    try {
      asked = (JSON.parse(route.request().postData() ?? '{}') as { name?: string }).name ?? ''
    } catch {
      asked = ''
    }
    if (asked === 'history') await new Promise((resolve) => setTimeout(resolve, 1500))
    await route.continue()
  })

  // 格子头里的 --wait 1：门读它，一秒就带着原因回来，代码还在睡。
  await page
    .getByLabel('代码')
    .fill(
      "%%loommux --wait 1 --silence 2\nimport time\nprint('started', flush=True)\ntime.sleep(3)\nprint('done')",
    )
  await page.getByRole('button', { name: '交一格并等' }).click()
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('还在跑', { timeout: 20_000 })
  // 槽位还认这一格的时候，原文一直在手上：答案到的那一刻就该看得到，不是“正在凭票号取”。
  expect(await page.getByRole('region', { name: '原文', exact: true }).innerText()).toContain(
    'started',
  )
  // 为什么醒：门写在响应头上，页面照它说，并给一个接着等。
  const head = page.getByRole('heading', { name: /Agent 读到的那一页/ })
  await expect(head).toContainText('到点了还没结束')
  await page.getByRole('button', { name: '接着等' }).click()
  await expect(read).toContainText('done', { timeout: 20_000 })
  await expect(page.getByRole('button', { name: '接着等' })).toHaveCount(0)
})

test('原文按票号取：别人交了下一格，右边仍是刚才交的那一格的原文', async ({ page, request }) => {
  const id = await kernel(request, 'notary')

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, id).click()
  await page.getByLabel('代码').fill("print('first')")
  await page.getByRole('button', { name: '交一格并等' }).click()

  // 这一页是哪一格的：门把票号写在响应头上，右边的原文按它取。
  const read = page.getByLabel('那一页的正文')
  await expect(read).toContainText('first', { timeout: 20_000 })
  const original = page.getByRole('region', { name: '原文', exact: true })
  await expect(original).toContainText('cell-1')
  await expect(original).toContainText('first')

  // 别人交了第二格，槽位上的就不是这一格了；原文仍然是对面那一页的那一格。
  await submit(request, id, 2, "print('second')")
  await expect(original).toContainText('first')
  await expect(original).not.toContainText('second')
})

test('Agent 视角往组里的子 kernel 交一格：号里的 / 经路由原样到门，交给的就是那一台', async ({
  page,
  request,
}) => {
  const team = await kernel(request, 'team')
  const aide = await kernel(request, 'aide', team)

  await page.goto('/#/agent')
  await page.getByRole('combobox', { name: 'kernel' }).click()
  await optionOf(page, aide).click()
  // 那一台自己说它是几号：守护者拉起它时把号写进它的环境。
  await page.getByLabel('代码').fill("import os; print('我是', os.environ['LOOMMUX_KERNEL'])")
  await page.getByRole('button', { name: '交一格并等' }).click()
  await expect(page.getByLabel('那一页的正文')).toContainText(`我是 ${aide}`, { timeout: 20_000 })
  await expect(page.getByRole('region', { name: '原文', exact: true })).toContainText(
    `我是 ${aide}`,
  )
})
