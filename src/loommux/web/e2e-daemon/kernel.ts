/* 让真的 kernel 里一格停在半路的办法，与经门直接按一条命令：e2e-daemon 里的详情页测试共用。 */
import type { APIRequestContext } from '@playwright/test'

import { state } from './api.ts'
import { expect } from './test.ts'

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
