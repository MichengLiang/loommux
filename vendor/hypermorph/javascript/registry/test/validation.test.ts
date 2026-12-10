import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveView } from '../../view/index.js'
import { validateCommand, violationField, violationText, type Violation } from '../live/validation.ts'

// 描述按 pydantic 生成的样子写：可以是 None 的类型是 anyOf，记录引用共享定义，set 写着 uniqueItems。
const descriptor = {
  object_id: 'pot', name: 'Pot', qualname: 'Pot', module: 'garden', description: null,
  schema_definitions: {
    Order: { type: 'object', title: 'Order', properties: { ml: { type: 'integer', minimum: 10 } }, required: ['ml'] },
  },
  fields: [{ name: 'slots', type: 'list[str]', update_mode: 'collection', metadata: [], value_schema: { type: 'array', items: { type: 'string' } } }],
  commands: [
    { name: 'water', return_type: 'int', return_schema: { type: 'integer' }, parameters: [
      { name: 'ml', type: 'int', kind: 'positional_or_keyword', required: true, metadata: [], value_schema: { type: 'integer', minimum: 10, maximum: 500 } },
      { name: 'note', type: 'str | None', kind: 'positional_or_keyword', required: false, metadata: [], default: null,
        value_schema: { anyOf: [{ type: 'string', maxLength: 4 }, { type: 'null' }] } },
    ] },
    { name: 'order', return_type: 'None', return_schema: { type: 'null' }, parameters: [
      { name: 'order', type: 'Order', kind: 'positional_or_keyword', required: true, metadata: [], value_schema: { $ref: '#/$defs/Order' } },
      { name: 'amounts', type: 'int', kind: 'var_positional', required: false, metadata: [], value_schema: { type: 'integer', minimum: 1 } },
    ] },
    { name: 'lenient', return_type: 'None', return_schema: { type: 'null' }, parameters: [
      { name: 'digits', type: 'str', kind: 'positional_or_keyword', required: false, metadata: [], default: '', value_schema: { type: 'string', pattern: '^\\d+$' } },
      { name: 'named', type: 'str', kind: 'positional_or_keyword', required: false, metadata: [], default: '', value_schema: { type: 'string', pattern: '^(?P<n>a)$' } },
      { name: 'tags', type: 'set[int]', kind: 'positional_or_keyword', required: false, metadata: [], default: [], value_schema: { type: 'array', items: { type: 'integer' }, uniqueItems: true } },
      { name: 'when', type: 'datetime', kind: 'positional_or_keyword', required: false, metadata: [], default: '', value_schema: { type: 'string', format: 'date-time' } },
      { name: 'broken', type: 'X', kind: 'positional_or_keyword', required: false, metadata: [], default: 0, value_schema: { $ref: '#/$defs/Missing' } },
    ] },
    { name: 'move', return_type: 'None', return_schema: { type: 'null' }, parameters: [
      { name: 'to', type: 'str | None', kind: 'positional_or_keyword', required: false, metadata: [], default: null,
        value_schema: { anyOf: [{ type: 'string' }, { type: 'null' }] }, options_from: 'slots' },
    ] },
  ],
}

const view = resolveView(descriptor, { version: 0, state: { slots: ['a', 'b'] }, unavailable: {} })
const command = (name: string) => view.commands.find((item) => item.name === name)!
const shapes = (violations: Violation[]) => violations.map(({ path, keyword, params }) => ({ path, keyword, params }))

test('a bound is reported in the words the Runtime uses, and both say the same sentence', () => {
  const found = validateCommand(command('water'), { ml: 7 })
  assert.deepEqual(shapes(found), [{ path: ['ml'], keyword: 'minimum', params: { limit: 10 } }])
  // Runtime 拒绝同一个值时交来的违规（hypermorph.Violation 的线上形状）。
  const runtime: Violation = { path: ['ml'], keyword: 'minimum', params: { limit: 10 }, message: 'Input should be greater than or equal to 10' }
  assert.equal(violationText(found[0]), violationText(runtime))
  assert.equal(violationText(runtime), '不能小于 10')
  assert.equal(violationField(runtime), 'ml')
})

test('a nullable parameter reports only the branch that explains the value', () => {
  assert.deepEqual(shapes(validateCommand(command('water'), { ml: 10, note: '太长太长了' })), [{ path: ['note'], keyword: 'maxLength', params: { limit: 4 } }])
  assert.deepEqual(validateCommand(command('water'), { ml: 10, note: null }), [])
})

test('a missing parameter, a missing record field and a variadic item each point where they belong', () => {
  const missing = validateCommand(command('water'), {})
  assert.deepEqual(shapes(missing), [{ path: [], keyword: 'required', params: { missingProperty: 'ml' } }])
  assert.equal(violationField(missing[0]), 'ml')
  assert.equal(violationText(missing[0]), '必须填写')
  const record = validateCommand(command('order'), { order: {}, amounts: [1, 0] })
  assert.deepEqual(shapes(record), [
    { path: ['order'], keyword: 'required', params: { missingProperty: 'ml' } },
    { path: ['amounts', 1], keyword: 'minimum', params: { limit: 1 } },
  ])
  assert.equal(violationText(record[0]), '缺少 ml')
  assert.equal(violationText({ path: ['order', 'ml'], keyword: 'minimum', params: { limit: 10 }, message: '' }), 'ml 不能小于 10')
})

test('what the page cannot judge like the Runtime is left to the Runtime', () => {
  // \d 在 Python 一侧认别的文字的数字；Python 的命名组 JavaScript 编译不了；set 收下重复；日期时间可以不带时区；
  // 引用不存在的定义，整份编不过，这个参数交给 Runtime，其余照常检查。
  const values = { digits: '١٢٣', named: 'b', tags: [1, 1], when: '2026-11-01T10:00:00', broken: 'x' }
  assert.deepEqual(validateCommand(command('lenient'), values), [])
})

test('OptionsFrom is checked against the values the view took from the state, and None means no choice', () => {
  assert.deepEqual(shapes(validateCommand(command('move'), { to: 'c' })), [{ path: ['to'], keyword: 'enum', params: {} }])
  assert.deepEqual(validateCommand(command('move'), { to: 'a' }), [])
  assert.deepEqual(validateCommand(command('move'), { to: null }), [])
})

test('words outside the vocabulary, and a domain validator, are shown as they were said', () => {
  assert.equal(violationText({ path: ['n'], keyword: null, params: {}, message: '只收偶数' }), '只收偶数')
})
