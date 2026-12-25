/*
 * 守护者升级、页面重新构建以后，还开着的旧页面自己换新（src/main.tsx）。怎样算换了一份由壳判断，在 showhouse 里测过；这里只证明
 * 组合根接上了它，并且人正往写一格里打字时不打断。
 */
import { addressOf, on } from './kernel-page.ts'
import { expect, test } from './test.ts'

test('正写着一格时不打断，回到列表才换新；写的字还在', async ({ page, keeper }) => {
  const kernel = keeper.kernel('旧页面')
  await page.goto(addressOf(kernel.id))
  const { editor } = on(page)
  await editor.pressSequentially('x = 1')
  await page.evaluate(() => Object.assign(window, { opened: true }))
  // 此后问起入口，答的都是另一份的名字。
  await page.route(
    (url) => url.pathname === '/assets/',
    async (route) => {
      if (route.request().resourceType() !== 'fetch') return route.fallback()
      const answer = await route.fetch()
      const body = (await answer.text()).replaceAll('.js"', '-new.js"')
      return route.fulfill({ response: answer, body })
    },
  )
  const asked = page.waitForResponse((answer) => new URL(answer.url()).pathname === '/assets/')
  // Vite 取不到用到才取的一块时发的就是它。
  await page.evaluate(() => window.dispatchEvent(new Event('vite:preloadError')))
  await (await asked).finished()
  await editor.pressSequentially('23')
  expect(await page.evaluate(() => 'opened' in window)).toBe(true)

  await page.getByRole('navigation', { name: '所在位置' }).getByRole('link').click()
  await page.waitForFunction(() => !('opened' in window))
  await page.goto(addressOf(kernel.id))
  await expect(editor).toHaveText('x = 123')
})
