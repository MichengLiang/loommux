import test from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import type { Detail, HostingState } from '../hosting/types'
import type { TaskSight } from '../hosting/use-task'
import type { Outcome } from '../live/use-live'
import { EMPTY, hostingLive } from './hosting-fixture'

/*
 * useTask 的交接（hypermorph 的 docs/explanation/hosting.rst“看板：管家被看见的样子”）：一件在板上时读板上那一项；
 * 落了地、板上没有了，经 detail 取一次，回答到达之前交回板上看到的最后一版，不闪成空白；档案里也没有时交回原因。
 * 真的 React 在 JSDOM 里渲染，detail 的回答由测试决定什么时候到。
 */

const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://desk/' })
// react-dom 在模块初始化时判断有没有 DOM，所以全局先就位，组件在下面动态导入。
for (const name of ['window', 'document', 'navigator', 'HTMLElement', 'Node', 'Element', 'Event', 'getComputedStyle'])
  Object.defineProperty(globalThis, name, { value: dom.window[name as keyof typeof dom.window], configurable: true, writable: true })
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const { act } = await import('react')
const { createRoot } = await import('react-dom/client')
const { useTask } = await import('../hosting/use-task.ts')

function deferred() {
  let resolve!: (outcome: Outcome) => void
  const promise = new Promise<Outcome>((done) => (resolve = done))
  return { promise, resolve }
}

async function watch(taskId: string, invoke: () => Promise<Outcome>) {
  const sights: TaskSight[] = []
  function Probe({ state }: { state: HostingState }) {
    // 每次渲染都是一份新的视图模型，和观察每来一帧时一样。
    sights.push(useTask(hostingLive(state, invoke), taskId))
    return null
  }
  const root = createRoot(document.getElementById('root')!)
  const show = (state: HostingState) => act(async () => root.render(<Probe state={state} />))
  return { sights, show, unmount: () => act(async () => root.unmount()) }
}

const flying = { group: 'g', business: 'tell', params: {}, phase: 'flying' as const, streams: { output: '一半' }, latest: 'output', log: [], now: null, version: 1 }

test('落地的那一刻留着板上最后一版，detail 到了换成档案里的全文；只取一次', async () => {
  const answer = deferred()
  let calls = 0
  const { sights, show, unmount } = await watch('task-1', () => {
    calls += 1
    return answer.promise
  })
  await show({ ...EMPTY, flights: { 'task-1': flying } })
  assert.equal(sights.at(-1)?.task?.where, 'flying')

  const landed = { ...EMPTY, recent: [{ id: 'task-1', group: 'g', business: 'tell', ending: 'completed' as const, excerpt: '全文', error: null }] }
  await show(landed)
  await show(landed)
  const handing = sights.at(-1)!
  assert.equal(handing.fetching, true)
  assert.equal(handing.task?.streams.output, '一半')
  assert.ok(sights.every((sight) => sight.task !== null), '交接期间不闪成空白')

  const detail: Detail = { ...flying, id: 'task-1', ending: 'completed', phase: null, streams: { output: '一半与全文' }, settings: { concurrency: 4 }, error: null }
  await act(async () => answer.resolve({ ok: true, value: detail }))
  const after = sights.at(-1)!
  assert.equal(after.fetching, false)
  assert.equal(after.task?.where, 'landed')
  assert.equal(after.task?.ending, 'completed')
  assert.equal(after.task?.streams.output, '一半与全文')
  assert.equal(calls, 1)
  await unmount()
})

test('板上没有、档案里也没有：交回 detail 说的原因', async () => {
  const { sights, show, unmount } = await watch('task-9', async () => ({ ok: false, failure: 'local', status: 0, message: '没有在飞或落了地的任务 task-9' }))
  await show(EMPTY)
  const last = sights.at(-1)!
  assert.equal(last.task, null)
  assert.equal(last.fetching, false)
  assert.equal(last.reason, '没有在飞或落了地的任务 task-9')
  await unmount()
})

test('排着的一件读板上的意图，不去取 detail', async () => {
  let calls = 0
  const { sights, show, unmount } = await watch('task-4', async () => {
    calls += 1
    return { ok: true, value: null }
  })
  await show({ ...EMPTY, queued: { 第二批: [{ id: 'task-4', business: 'tell', params: { topic: '水' } }] } })
  assert.equal(sights.at(-1)?.task?.where, 'queued')
  assert.equal(sights.at(-1)?.task?.group, '第二批')
  assert.equal(calls, 0)
  await unmount()
})

test('排着的一件被撤回：板上没有了、detail 也拒绝，最后一版标成 gone，带着原因；全程不闪空白', async () => {
  const answer = deferred()
  const { sights, show, unmount } = await watch('task-4', () => answer.promise)
  await show({ ...EMPTY, queued: { 第二批: [{ id: 'task-4', business: 'tell', params: { topic: '水' } }] } })
  assert.equal(sights.at(-1)?.task?.where, 'queued')

  await show(EMPTY)
  await show(EMPTY)
  assert.equal(sights.at(-1)?.fetching, true)
  assert.equal(sights.at(-1)?.task?.where, 'queued', 'detail 回答之前还不知道它去了哪里')

  await act(async () => answer.resolve({ ok: false, failure: 'remote', status: 422, message: '没有在飞或落了地的任务 task-4' }))
  const gone = sights.at(-1)!
  assert.equal(gone.task?.where, 'gone')
  assert.equal(gone.task?.group, '第二批', '身份照旧')
  assert.deepEqual(gone.task?.params, { topic: '水' })
  assert.equal(gone.reason, '没有在飞或落了地的任务 task-4')
  assert.equal(gone.fetching, false)
  assert.ok(sights.every((sight) => sight.task !== null), '交接期间不闪成空白')
  await unmount()
})
