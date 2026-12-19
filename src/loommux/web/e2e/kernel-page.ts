/* Kernel 详情页上的几处：两层的 kernel 详情测试共用。 */
import type { Page } from '@playwright/test'

export const addressOf = (id: string, query = '') => `/#/kernels/${encodeURIComponent(id)}${query}`

/** 这一页上的几处：列表、正在看的那一格、写一格。 */
export const on = (page: Page) => {
  const form = page.getByRole('form', { name: '写一格' })
  return {
    rows: page.getByRole('navigation', { name: '格子' }).getByRole('link'),
    current: page.getByRole('navigation', { name: '格子' }).locator('[aria-current]'),
    cell: (number: number) => page.getByRole('region', { name: `In [${number}]`, exact: true }),
    code: page.getByRole('region', { name: '代码', exact: true }),
    original: page.getByRole('region', { name: '原文', exact: true }),
    agent: page.getByRole('region', { name: 'Agent 读到的', exact: true }),
    toAgent: page.getByRole('button', { name: 'Agent 读到的' }),
    form,
    editor: form.getByRole('textbox'),
    run: form.getByRole('button', { name: '运行' }),
    glance: form.getByRole('button', { name: '看一眼' }),
    said: form.getByRole('status'),
  }
}
