import test from 'node:test'
import assert from 'node:assert/strict'
import { renderToStaticMarkup } from 'react-dom/server'
import { HostingBoard } from '../hosting/hosting-board'
import { TaskView } from '../hosting/task-view'
import type { Flight } from '../hosting/types'
import { EMPTY, hostingLive } from './hosting-fixture'

/*
 * 托管看板的两块屏幕（hypermorph 的 docs/explanation/hosting.rst“看板：管家被看见的样子”）：屏幕上的字取自描述，
 * 一件叫什么由业务表给，停掉与撤回撤不回来、先确认。原子是 test/ui.tsx 的替身。
 */

const flight = (extra: Partial<Flight> = {}): Flight => ({
  group: '第一批',
  business: 'tell',
  params: { topic: '水' },
  phase: 'flying',
  streams: {},
  latest: null,
  log: [],
  now: null,
  version: 1,
  ...extra,
})
const href = (id: string) => `#/task/${id}`

test('四块的标题是字段的标题，阶段与结局写 ValueTitles 的说法；空的一块写“无”', () => {
  const state = {
    ...EMPTY,
    flights: { 'task-2': flight(), 'task-3': flight({ phase: 'cancelling' }) },
    recent: [{ id: 'task-1', group: '第一批', business: 'tell', ending: 'failed' as const, excerpt: '', error: '对面断了' }],
  }
  const html = renderToStaticMarkup(<HostingBoard hosting={hostingLive(state)} taskHref={href} />)
  for (const title of ['在飞的', '排着的组', '刚落地的', '钉着的']) assert.match(html, new RegExp(`data-ui="card-title">${title}<`))
  assert.match(html, /data-status="flying"[^>]*>.*飞行中</)
  assert.match(html, /data-status="cancelling"[^>]*>.*取消中</)
  assert.match(html, /data-status="failed"[^>]*>.*失败</)
  assert.match(html, /text-destructive[^>]*>对面断了</)
  // 替身的 Card 不带属性：按标题找到那一块，它的内容是“无”。
  assert.match(html, /排着的组<span[^>]*>0<\/span><\/span><\/span><span data-ui="card-content"><p[^>]*>无</)
  assert.match(html, /<a href="#\/task\/task-2"/)
})

test('停掉在飞的一件先确认；取消中的不再给按钮；排着的一组可以开跑、每件可以撤回', () => {
  const state = {
    ...EMPTY,
    flights: { 'task-2': flight(), 'task-3': flight({ phase: 'cancelling' }) },
    queued: { 第二批: [{ id: 'task-4', business: 'tell', params: {} }] },
  }
  const html = renderToStaticMarkup(<HostingBoard hosting={hostingLive(state)} taskHref={href} />)
  const row = (id: string) => html.slice(html.indexOf(`data-task="${id}"`), html.indexOf('</li>', html.indexOf(`data-task="${id}"`)))
  assert.match(row('task-2'), /data-ui="alert-dialog".*取消一件？这件事撤不回来/)
  assert.doesNotMatch(row('task-3'), /data-command="cancel"/)
  assert.match(row('task-4'), /取消一件？这件事撤不回来/)
  assert.match(html, /data-group="第二批".*data-command="start".*开跑一组/)
})

test('业务表给一件起名、写在飞那一行的摘要；表里没有的业务只写编号，摘要是最后长的那条输出的最后一行', () => {
  const state = {
    ...EMPTY,
    flights: {
      'task-2': flight({ now: { step: 3 } }),
      'task-5': flight({ business: 'tail', streams: { stdout: '第一行\n最后一行\n' }, latest: 'stdout' }),
    },
  }
  const businesses = { tell: { label: (params: Record<string, unknown>) => `讲${String(params.topic)}`, summary: (now: unknown) => `第 ${(now as { step: number }).step} 步` } }
  const html = renderToStaticMarkup(<HostingBoard hosting={hostingLive(state)} taskHref={href} businesses={businesses} />)
  assert.match(html, /task-2<\/a><span[^>]*>讲水</)
  assert.match(html, /第 3 步/)
  assert.match(html, /task-5<\/a><span[^>]*data-status/)
  assert.match(html, /title="最后一行"/)
})

test('看一件：输出照业务表的名字与顺序，日志一行一条画成追加的文字，错误写出来', () => {
  const hosting = hostingLive(EMPTY)
  const task = {
    id: 'task-7', where: 'landed' as const, group: '第一批', business: 'ask', params: {}, phase: null, ending: 'failed' as const,
    streams: { output: '答', thinking: '想' }, log: ['连上了', '对面断了'], now: null, version: 1, settings: {}, error: '读超时',
  }
  const businesses = { ask: { streams: { thinking: '思考', output: '回答' } } }
  const html = renderToStaticMarkup(<TaskView hosting={hosting} sight={{ task, fetching: false, reason: null }} taskId="task-7" businesses={businesses} />)
  assert.match(html, /data-streams="thinking output"/)
  assert.match(html, /aria-label="思考"/)
  assert.match(html, /aria-label="回答"/)
  assert.match(html, /aria-label="日志"[^]*连上了\n对面断了/)
  assert.match(html, /aria-label="错误"[^]*role="alert"[^>]*>读超时</)
  assert.match(html, /data-status="failed"/)
  // 落了地的一件不再给停掉的按钮。
  assert.doesNotMatch(html, /data-command="cancel"/)
})

test('看一件：板上没有、档案里也没有时写出原因', () => {
  const html = renderToStaticMarkup(<TaskView hosting={hostingLive(EMPTY)} sight={{ task: null, fetching: false, reason: '没有在飞或落了地的任务 task-9' }} taskId="task-9" />)
  assert.match(html, /data-ui="card-title">task-9</)
  assert.match(html, /role="alert"[^>]*>没有在飞或落了地的任务 task-9</)
})

test('看一件：不在了的一件（撤回）只写身份与原因，不画状态、不给停掉的按钮', () => {
  const task = {
    id: 'task-4', where: 'gone' as const, group: '第二批', business: 'tell', params: { topic: '水' }, phase: null, ending: null,
    streams: {}, log: [], now: null, version: null, settings: null, error: null,
  }
  const businesses = { tell: { label: (params: Record<string, unknown>) => `讲${String(params.topic)}` } }
  const html = renderToStaticMarkup(
    <TaskView hosting={hostingLive(EMPTY)} sight={{ task, fetching: false, reason: '没有在飞或落了地的任务 task-4' }} taskId="task-4" businesses={businesses} />,
  )
  assert.match(html, /data-ui="card-title">讲水</)
  assert.match(html, />第二批</)
  assert.match(html, /role="alert"[^>]*>没有在飞或落了地的任务 task-4</)
  assert.doesNotMatch(html, /data-status=/)
  assert.doesNotMatch(html, /data-command="cancel"/)
  assert.doesNotMatch(html, /card-content/)
})

test('看一件：排着的一件状态写 Intent 形状的标题“排着”，不借区块的“排着的组”；停掉按钮不被拉成整行宽', () => {
  const task = {
    id: 'task-4', where: 'queued' as const, group: '第二批', business: 'tell', params: {}, phase: null, ending: null,
    streams: {}, log: [], now: null, version: null, settings: null, error: null,
  }
  const html = renderToStaticMarkup(<TaskView hosting={hostingLive(EMPTY)} sight={{ task, fetching: false, reason: null }} taskId="task-4" />)
  assert.match(html, /data-status="queued"[^>]*>.*排着</)
  assert.doesNotMatch(html, /排着的组/)
  assert.match(html, /<div class="flex"><div class="flex max-w-full min-w-0 flex-col gap-1" data-command="cancel"/)
})

test('看板的链接由应用交：函数收链接的属性画它自己的元素，元素合并上链接的属性；不给时是普通的 <a>', () => {
  const state = { ...EMPTY, flights: { 'task-2': flight() } }
  const viaFunction = renderToStaticMarkup(
    <HostingBoard hosting={hostingLive(state)} taskHref={href} renderLink={(props) => <a data-router="" {...props} />} />,
  )
  assert.match(viaFunction, /<a data-router="" href="#\/task\/task-2" class="font-mono[^"]*">task-2<\/a>/)
  const viaElement = renderToStaticMarkup(<HostingBoard hosting={hostingLive(state)} taskHref={href} renderLink={<a data-element="" />} />)
  assert.match(viaElement, /<a data-element="" href="#\/task\/task-2" class="font-mono[^"]*">task-2<\/a>/)
  const plain = renderToStaticMarkup(<HostingBoard hosting={hostingLive(state)} taskHref={href} />)
  assert.match(plain, /<a href="#\/task\/task-2" class="font-mono[^"]*">task-2<\/a>/)
})
