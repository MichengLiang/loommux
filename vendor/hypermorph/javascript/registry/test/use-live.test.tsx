import test from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import type { CommandView } from '@hypermorph/view'
import type { Live } from '../live/use-live'

/*
 * 帧比渲染来得快时，useLive 的持有者不能每帧多排一次渲染：整页一份观察，每一帧都叫醒所有持有者，每帧多出的那一次让
 * React 的嵌套更新计数一路累加，越过上限就是 #185（seekcrowd#010，use-live.ts 里清理待定设定的那个 effect）。
 *
 * 条件用调度造出来，不靠真实时间里的量去碰（maintenance/testing.rst 的“测试的结论只取决于被测的那棵树”）：帧在微任务里
 * 一帧接一帧地到，React 排在下一个宏任务里的渲染总落在它们后面。每帧多排一次渲染的写法在这里第 52 帧前后必定越过上限，
 * 与面板数无关，所以一块面板就够；在真实浏览器里同样的缺陷要几块面板一起流、帧又真跑在渲染前面才看得到。
 *
 * 真的 @hypermorph/state、WatchProvider 与 useLive 一起跑，只把服务端换掉：全局的 EventSource 与 fetch 是替身。
 */

const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://desk/' })
// react-dom 在模块初始化时判断有没有 DOM，所以全局先就位，组件在下面动态导入。node --test 每个文件一个进程，不漏给别的测试。
for (const name of ['window', 'document', 'navigator', 'HTMLElement', 'HTMLIFrameElement', 'Node', 'Element', 'Event', 'getComputedStyle'])
  Object.defineProperty(globalThis, name, { value: dom.window[name as keyof typeof dom.window], configurable: true, writable: true })

class FakeSource {
  static CLOSED = 2
  static last: FakeSource | null = null
  readyState = 1
  onerror: (() => void) | null = null
  listeners = new Map<string, ((event: { type: string; data: string }) => void)[]>()
  constructor(readonly url: string) {
    FakeSource.last = this
  }
  addEventListener(name: string, listener: (event: { type: string; data: string }) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), listener])
  }
  emit(name: string, data: unknown) {
    for (const listener of this.listeners.get(name) ?? []) listener({ type: name, data: JSON.stringify(data) })
  }
  close() {
    this.readyState = FakeSource.CLOSED
  }
}

const declarations: { objects: string[] }[] = []
Object.assign(globalThis, {
  EventSource: FakeSource,
  fetch: async (_url: string, init: RequestInit = {}) => {
    if (init.method === 'PUT') {
      declarations.push(JSON.parse(String(init.body)))
      return new Response(JSON.stringify({ absent: [] }), { status: 200, headers: { 'content-type': 'application/json' } })
    }
    // 描述永远在路上：面板没有描述也照样持有、照样收帧，而回答一个失败会让描述缓存按退避重取，计时器留住进程。
    return new Promise<Response>(() => {})
  },
})

const { createRoot } = await import('react-dom/client')
const { WatchProvider } = await import('../live/watching.tsx')
const { useLive } = await import('../live/use-live.ts')

function Panel({ id }: { id: string }) {
  const live = useLive(id)
  return <section data-panel={id} data-version={live.version ?? ''} />
}

const LIFE = { runtime: 'r', order: 1 }
const macrotask = () => new Promise((done) => setImmediate(done))

test('a holder survives frames that always arrive before the render they schedule', async () => {
  const errors: unknown[] = []
  const root = createRoot(document.getElementById('root')!, {
    onUncaughtError: (error) => errors.push(error),
    onRecoverableError: (error) => errors.push(error),
  })
  root.render(
    <WatchProvider>
      <Panel id="ticker" />
    </WatchProvider>,
  )
  while (FakeSource.last === null) await macrotask()
  const source = FakeSource.last
  source.emit('opened', { watch: 'w1' })
  while (!declarations.at(-1)?.objects.includes('ticker')) await macrotask()
  source.emit('snapshot', { object_id: 'ticker', life: LIFE, frame: { version: 0, state: { value: 0 }, unavailable: {}, cold: false } })
  await macrotask()

  const last = 300
  for (let version = 1; version <= last; version++) {
    source.emit('update', {
      object_id: 'ticker',
      life: LIFE,
      frame: { since: version - 1, version, operations: [{ operation: 'set', path: '/value', value: version }] },
    })
    await Promise.resolve()
  }
  for (let round = 0; round < 5; round++) await macrotask()

  assert.deepEqual(errors, [])
  assert.equal(document.querySelector('[data-panel="ticker"]')?.getAttribute('data-version'), String(last))
  root.unmount()
})

test('invoke preserves remote execution facts and distinguishes unknown from local failures', async () => {
  let live: Live
  function Probe() {
    live = useLive('creator')
    return null
  }
  const root = createRoot(document.getElementById('root')!)
  root.render(<WatchProvider><Probe /></WatchProvider>)
  await macrotask()
  const originalFetch = globalThis.fetch
  const command = { name: 'create', sets: null, parameters: [] } as unknown as CommandView
  try {
    for (const phase of ['admission', 'execution', 'result']) {
      const envelope = {
        identifier: 'domain.TargetExistsError', phase, message: '目标已存在', arguments: ['occupied'],
        data: { violations: [{ path: ['target'], keyword: 'minLength', params: { limit: 1 }, message: '不能为空' }] },
        executed: phase !== 'admission', committed: phase === 'result',
      }
      globalThis.fetch = async () => Response.json({ error: envelope }, { status: 409 })
      const outcome = await live!.invoke(command)
      assert.equal(outcome.ok, false)
      if (outcome.ok || outcome.failure !== 'remote') assert.fail('expected remote failure')
      assert.equal(outcome.status, 409)
      for (const key of ['identifier', 'phase', 'executed', 'committed', 'arguments', 'data'] as const)
        assert.deepEqual(outcome.error[key], envelope[key])
      assert.deepEqual(outcome.violations, envelope.data.violations)
    }
    for (const response of [
      () => Promise.reject(new TypeError('network')),
      async () => new Response('<html>gateway</html>', { status: 502 }),
      async () => new Response('{broken', { status: 200 }),
    ]) {
      globalThis.fetch = response
      const outcome = await live!.invoke(command)
      assert.equal(outcome.ok, false)
      if (outcome.ok || outcome.failure !== 'unknown') assert.fail('expected unknown result')
      assert.equal(outcome.error.executed, null)
      assert.equal(outcome.error.committed, null)
    }
    let sent = 0
    globalThis.fetch = async () => { sent += 1; return Response.json({ value: null }) }
    const local = await live!.invoke(command, { target: BigInt(1) })
    assert.equal(local.ok, false)
    if (local.ok || local.failure !== 'local') assert.fail('expected local input failure')
    assert.equal(sent, 0)
    assert.equal((local.error as { executed: boolean }).executed, false)
  } finally {
    globalThis.fetch = originalFetch
    root.unmount()
  }
})
