import test from 'node:test'
import assert from 'node:assert/strict'
import type { CommandView, ParameterView, Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { Input } from '../live/matching'
import { UnparsedJson, validateCommand, violationText } from '../live/validation'

/*
 * 结构的值怎样填（docs/explanation/matching/defaults.rst 的“结构的值”）：记录填成一组字段，成员不是文字的一列逐项填，
 * 映射、元组与说不出形状的值按 JSON 填；报错用标题说出是第几项、哪个字段。原子是 test/ui.tsx 的替身，看的是画了
 * 哪些件、名字与星号；逐项的加与删在管家示例的真页面上走（tests/examples/steward/steward_journey.mjs）。
 */

const text = (extra: Partial<Shape> = {}): Shape => ({ kind: 'text', marks: [], ...extra }) as Shape
const number: Shape = { kind: 'number', integer: true, marks: [] } as Shape
const telling: Shape = {
  kind: 'record',
  marks: [],
  title: '一件讲述',
  fields: [
    { name: 'topic', required: true, shape: text({ title: '话题', minLength: 1 } as Partial<Shape>) },
    { name: 'lines', required: false, shape: { ...number, title: '讲几行', description: '不给时讲三行' } as Shape },
  ],
} as Shape
const tellings: Shape = { kind: 'collection', items: telling, marks: [] } as Shape

const draw = (shape: Shape, value: unknown, error: string | null = null) =>
  renderToStaticMarkup(
    <Input id="p" shape={shape} value={value} onChange={() => {}} onBlur={() => {}} inputRef={() => {}} required error={error} described={{ 'aria-labelledby': 'p-label', 'aria-describedby': 'p-error' }} />,
  )

test('记录填成一组字段：标题是字段的名字，必填的写星号，解释在下面', () => {
  const html = draw(telling, { topic: '春' })
  assert.match(html, /role="group" aria-labelledby="p-label"/)
  assert.match(html, /data-ui="label">话题<span aria-hidden="true"[^>]*>\*</)
  assert.match(html, /data-ui="label">讲几行</)
  assert.doesNotMatch(html, /讲几行<span aria-hidden/)
  assert.match(html, /data-aria-labelledby="p-topic-label"/)
  assert.match(html, /id="p-lines-description"[^>]*>不给时讲三行</)
})

test('一列记录逐项填：每一项是一组字段，名字是第几项，可以删掉，末尾可以加一项；项上不写星号', () => {
  const html = draw(tellings, [{ topic: '春' }, { topic: '冬', lines: 9 }])
  assert.equal(html.match(/data-record=/g)?.length, 2)
  assert.match(html, />第 1 项</)
  assert.match(html, />第 2 项</)
  assert.doesNotMatch(html, /第 1 项<span aria-hidden/)
  assert.equal(html.match(/>删掉</g)?.length, 2)
  assert.match(html, />加一项</)
  // 有报错时，里面的每一处输入框都指向参数那一格的报错行。
  assert.doesNotMatch(html, /data-aria-describedby="p-error"/)
  const failing = draw(tellings, [{ topic: '' }], '第 1 项的「话题」至少 1 个字')
  assert.match(failing, /data-aria-describedby="p-error" data-aria-labelledby="p-0-topic-label"/)
  assert.match(failing, /data-aria-describedby="p-0-lines-description p-error"/)
})

test('一列数逐项填数字框；一列文字照旧是多行输入框', () => {
  const numbers = draw({ kind: 'collection', items: number, marks: [] } as Shape, [3, 5])
  assert.equal(numbers.match(/data-type="number"/g)?.length, 2)
  const lines = draw({ kind: 'collection', items: text(), marks: [] } as Shape, ['a', 'b'])
  assert.match(lines, /data-ui="textarea"/)
  assert.doesNotMatch(lines, />加一项</)
})

test('映射、元组与说不出形状的值按 JSON 填', () => {
  for (const shape of [
    { kind: 'mapping', keys: text(), values: number, marks: [] },
    { kind: 'tuple', items: [number, text()], marks: [] },
    { kind: 'unknown', schema: {}, marks: [] },
  ] as Shape[]) {
    assert.match(draw(shape, undefined), /data-code-input="json"/, shape.kind)
  }
})

const parameter = (name: string, shape: Shape, schema: unknown): ParameterView =>
  ({ name, title: null, description: null, kind: 'positional_or_keyword', variadic: false, required: true, hasDefault: false, optionsFrom: null, shape, schema }) as ParameterView
const command = (parameters: ParameterView[]) => ({ name: 'tell', parameters }) as unknown as CommandView

test('报错用标题说出是第几项、哪个字段；没给形状时照路径', () => {
  const schema = {
    type: 'array',
    items: { type: 'object', properties: { topic: { type: 'string', minLength: 1 }, lines: { type: 'integer' } }, required: ['topic'] },
  }
  const tell = command([parameter('items', tellings, schema)])
  const found = validateCommand(tell, { items: [{ topic: '春' }, { topic: '' }, { lines: 3 }] })
  assert.deepEqual(
    found.map((violation) => violationText(violation, tellings)),
    ['第 2 项的「话题」至少 1 个字', '第 3 项缺少「话题」'],
  )
  assert.equal(violationText(found[0]), '1.topic 至少 1 个字')
  // Runtime 交来的下标是数。
  assert.equal(violationText({ path: ['items', 1, 'topic'], keyword: 'minLength', params: { limit: 1 }, message: '' }, tellings), '第 2 项的「话题」至少 1 个字')
})

test('按 JSON 填的地方写得不是 JSON：不拿去对 schema，说出它不是 JSON；嵌在一列记录里也找得到', () => {
  const mapping: Shape = { kind: 'mapping', keys: text(), values: number, marks: [] } as Shape
  const headers = command([parameter('headers', mapping, { type: 'object' })])
  const [top] = validateCommand(headers, { headers: new UnparsedJson('{"a":', 'Unexpected end of JSON input') })
  assert.equal(violationText(top, mapping), '不是 JSON：Unexpected end of JSON input')
  const nested: Shape = { kind: 'collection', items: { kind: 'record', marks: [], fields: [{ name: 'extra', required: false, shape: mapping }] }, marks: [] } as Shape
  const listed = command([parameter('items', nested, { type: 'array' })])
  const [inside] = validateCommand(listed, { items: [{}, { extra: new UnparsedJson('x', 'Unexpected token') }] })
  assert.equal(violationText(inside, nested), '第 2 项的「extra」：不是 JSON：Unexpected token')
})
