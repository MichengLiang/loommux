import test from 'node:test'
import assert from 'node:assert/strict'
import type { CommandView, ParameterView, Shape } from '@hypermorph/view'
import { JSDOM } from 'jsdom'
import type { Live } from '../live/use-live'

/*
 * 表单的起始值：默认值是 None 的参数（X | None = None）不进起始值——输入框空着就是“不给”，不给时 Python 取的正是这个
 * None；放进去，文字框会把 null 写成 “null”。默认值不是 None 的照旧。
 */

const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://desk/' })
// react-dom 在模块初始化时判断有没有 DOM，所以全局先就位，钩子在下面动态导入。
for (const name of ['window', 'document', 'navigator', 'HTMLElement', 'Node', 'Element', 'Event', 'getComputedStyle'])
  Object.defineProperty(globalThis, name, { value: dom.window[name as keyof typeof dom.window], configurable: true, writable: true })
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const { act } = await import('react')
const { createRoot } = await import('react-dom/client')
const { useCommandForm } = await import('../live/use-command-form.ts')

const text: Shape = { kind: 'text', marks: [] } as Shape
const optional: Shape = { kind: 'optional', inner: text, marks: [] } as Shape
const parameter = (name: string, extra: Partial<ParameterView>): ParameterView =>
  ({ name, title: null, description: null, kind: 'positional_or_keyword', variadic: false, required: false, hasDefault: true, optionsFrom: null, shape: optional, schema: {}, ...extra }) as ParameterView
const configure = {
  name: 'configure', description: '改公共配置。', explanation: null, returns: null, raises: [], irreversible: false, modifies: null,
  result: { kind: 'unknown', schema: null, marks: [] }, caller: null, sets: null, kind: 'form', available: true, unavailable: null,
  parameters: [parameter('model', { default: null }), parameter('platform', { default: '拼多多', shape: text })],
} as unknown as CommandView
const live: Live = { objectId: 'steward', view: null, status: 'live', version: 1, life: null, invoke: async () => ({ ok: true, value: null }) }

test('默认值是 None 的参数不进起始值，默认值不是 None 的照旧', async () => {
  let values: Record<string, unknown> = {}
  function Probe() {
    values = useCommandForm(live, configure).form.getValues()
    return null
  }
  const root = createRoot(document.getElementById('root')!)
  await act(async () => root.render(<Probe />))
  assert.equal('model' in values, false)
  assert.equal(values.platform, '拼多多')
  await act(async () => root.unmount())
})
