/*
 * 三条 e2e 共用的对象接口：一个 kernel 此刻的状态、起一个 kernel、交一格并等它跑完。它们问的都是同一个守护进程的同一组
 * 路由，各写一份的代价是同一个等待条件在几个文件里慢慢长成几种；超时多久、等哪个字段、失败时说哪句话，改一处就漏两处。
 */
import { expect, type APIRequestContext } from '@playwright/test'

/** 一个 kernel 此刻的状态：对象快照里的 state。 */
export const state = async (request: APIRequestContext, name: string) =>
  (await (await request.get(`/objects/${name}/snapshot`)).json()).state

/** 申请一个 kernel，等它空闲，交回守护者发的号：创建之后它还要把解释器拉起来。 */
export async function kernel(
  request: APIRequestContext,
  description: string,
  parent?: string,
): Promise<string> {
  const created = await request.post('/objects/daemon/commands/create', {
    data: parent === undefined ? { description } : { description, parent },
  })
  expect(created.ok()).toBe(true)
  const name = (await created.json()).value as string
  await expect
    .poll(async () => (await state(request, name)).status, { timeout: 30_000 })
    .toBe('idle')
  return name
}

/** 交一格并等它跑完；格子号也等，别让下一格抢到前面去。 */
export async function submit(
  request: APIRequestContext,
  name: string,
  number: number,
  source: string,
) {
  const sent = await request.post(`/objects/${name}/commands/submit`, { data: { source } })
  expect(sent.ok()).toBe(true)
  await expect
    .poll(async () => (await state(request, name)).cell.number, { timeout: 30_000 })
    .toBe(number)
  await expect
    .poll(async () => (await state(request, name)).cell.status, { timeout: 30_000 })
    .toBe('ok')
}

/**
 * 一扇由用例打开的闸：拦住的请求 ``await opened``，用例采够了、看够了再 ``release()``。不按时长放：机器慢时，按住 300ms
 * 可能在页面走到要测的那一段之前就放开了（docs/explanation/testing.rst 的“判据只取决于被测的树”）。
 */
export function hold() {
  let release = () => {}
  const opened = new Promise<void>((done) => {
    release = done
  })
  return { opened, release: () => release() }
}
