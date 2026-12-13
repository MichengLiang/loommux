/* Kernel 详情页上的几处，与让一格停在半路的办法：kernel.spec.ts、compose.spec.ts 与 fetching.spec.ts 共用。 */
import type { APIRequestContext, Page } from '@playwright/test'

import { state } from './api.ts'
import { expect } from './fixtures.ts'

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

/** 一格停在一扇由用例打开的门前：kernel 的工作目录里出现 ``gate`` 这个文件才往下走。 */
export const GATE = `import pathlib, time
while not pathlib.Path('gate').exists(): time.sleep(0.02)`

export const send = async (request: APIRequestContext, id: string, name: string, source: string) =>
  expect((await request.post(`/objects/${id}/commands/${name}`, { data: { source } })).ok()).toBe(
    true,
  )

export const open = (request: APIRequestContext, id: string) =>
  send(request, id, 'look', "import pathlib; pathlib.Path('gate').touch()")

export const busy = (request: APIRequestContext, id: string) =>
  expect.poll(async () => (await state(request, id)).cell?.status).toBe('running')
