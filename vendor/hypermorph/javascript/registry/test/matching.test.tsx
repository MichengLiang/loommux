import test from 'node:test'
import assert from 'node:assert/strict'
import type { CommandView, Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { Control, defaultMatching, Input, type Matching, MatchingProvider, Value, type ValueProps } from '../live/matching'

/*
 * 那张表（docs/explanation/matching/table.rst）：画一个值从最具体的名字找起——类型的名字、值上的标记（照声明的顺序）、
 * 形状词；嵌套的值也经 <Value>，所以点名一次，它在记录里、集合里、可空的取值里都由同一个件画。原子是 test/ui.tsx 的替身。
 */

const number = (extra: Partial<Shape> = {}) => ({ kind: 'number', integer: true, marks: [], ...extra }) as Shape
const task: Shape = { kind: 'record', name: 'Task', marks: [], fields: [{ name: 'title', required: true, shape: { kind: 'text', marks: [] } }] }

function Named({ value }: ValueProps) {
  return <b data-by="Task">{(value as { title: string }).title}</b>
}

function Tagged({ mark }: ValueProps<{ unit: string }>) {
  return <i data-by="Unit">{mark.unit}</i>
}

const table = (values: Matching['values']): Matching => ({ ...defaultMatching, values: { ...defaultMatching.values, ...values } })
const html = (shape: Shape, value: unknown, matching?: Matching) =>
  renderToStaticMarkup(matching ? <MatchingProvider value={matching}><Value shape={shape} value={value} /></MatchingProvider> : <Value shape={shape} value={value} />)

test('不放 MatchingProvider 时用默认的表', () => {
  assert.match(html({ kind: 'toggle', marks: [] }, true), /aria-label="真"/)
})

test('类型的名字先于标记，标记先于形状词', () => {
  const shape = number({ name: 'Moisture', marks: [{ mark: 'Unit', unit: '%' }] })
  const Moisture = () => <b>表盘</b>
  const Number = () => <b>数</b>
  assert.equal(html(shape, 40, table({ Moisture, Unit: Tagged, number: Number })), '<b>表盘</b>')
  assert.equal(html(shape, 40, table({ Unit: Tagged, number: Number })), '<i data-by="Unit">%</i>')
  assert.equal(html(shape, 40, table({ number: Number })), '<b>数</b>')
})

test('几个标记都在表里时，照声明的顺序取第一个，件收到的是那个标记的字段', () => {
  const shape = number({ marks: [{ mark: 'Currency', code: 'CNY' }, { mark: 'Unit', unit: '元' }] })
  const Currency = ({ mark }: ValueProps<{ code: string }>) => <b>{mark.code}</b>
  assert.equal(html(shape, 1, table({ Unit: Tagged, Currency })), '<b>CNY</b>')
})

test('经类型的名字或形状词选中时，件收不到标记', () => {
  const seen: unknown[] = []
  const Spy = ({ mark }: ValueProps) => {
    seen.push(mark)
    return null
  }
  html(number({ name: 'Moisture', marks: [{ mark: 'Unit', unit: '%' }] }), 1, table({ Moisture: Spy }))
  html(number(), 1, table({ number: Spy }))
  assert.deepEqual(seen, [undefined, undefined])
})

test('点名一次处处生效：记录的字段、集合的成员、映射的值、可空的取值', () => {
  const matching = table({ Task: Named })
  const holder: Shape = { kind: 'record', marks: [], fields: [{ name: 'head', required: true, shape: task }] }
  const shapes: [Shape, unknown][] = [
    [holder, { head: { title: '买菜' } }],
    [{ kind: 'collection', items: task, marks: [] }, [{ title: '买菜' }]],
    [{ kind: 'mapping', keys: { kind: 'text', marks: [] }, values: task, marks: [] }, { a: { title: '买菜' } }],
    [{ kind: 'optional', inner: task, marks: [] }, { title: '买菜' }],
  ]
  for (const [shape, value] of shapes) assert.match(html(shape, value, matching), /<b data-by="Task">买菜<\/b>/)
})

test('可空的外壳只按 optional 查：空的时候是默认的记号，有值时由取值那一处照名字查', () => {
  // 无头层把取值上的名字也合在外壳上（view.rst）；外壳若按名字查，Task 的件就要自己处理 null。
  const optional: Shape = { kind: 'optional', name: 'Task', marks: [], inner: task }
  const matching = table({ Task: Named })
  assert.match(html(optional, null, matching), /没有值/)
  assert.doesNotMatch(html(optional, null, matching), /data-by/)
  assert.equal(html(optional, { title: '买菜' }, matching), '<b data-by="Task">买菜</b>')
})

test('应用的表缺了某个形状词时，那一项用默认的', () => {
  assert.match(html({ kind: 'toggle', marks: [] }, false, { ...defaultMatching, values: {} }), /aria-label="假"/)
})

test('填的时候走同一条链，查的是 inputs', () => {
  const Moisture = ({ id }: { id: string }) => <b>{id}</b>
  const matching: Matching = { ...defaultMatching, inputs: { ...defaultMatching.inputs, Moisture } }
  const props = { id: 'parameter-level', value: 1, onChange: () => {}, onBlur: () => {}, inputRef: () => {}, required: true, error: null, described: {} }
  const markup = renderToStaticMarkup(
    <MatchingProvider value={matching}>
      <Input {...props} shape={{ kind: 'optional', marks: [], inner: number({ name: 'Moisture' }) }} />
    </MatchingProvider>,
  )
  assert.equal(markup, '<b>parameter-level</b>')
})

test('按的时候按操作形状查 controls', () => {
  const command = { name: 'poke', kind: 'action', parameters: [] } as unknown as CommandView
  const Poke = ({ command }: { command: CommandView }) => <b>{command.name}</b>
  const matching: Matching = { ...defaultMatching, controls: { ...defaultMatching.controls, action: Poke } }
  const markup = renderToStaticMarkup(
    <MatchingProvider value={matching}>
      <Control command={command} live={{} as never} run={async () => ({ ok: true, value: null }) as never} triggerProps={{}} />
    </MatchingProvider>,
  )
  assert.equal(markup, '<b>poke</b>')
})
