import test from 'node:test'
import assert from 'node:assert/strict'
import type { CommandView, ObjectView, ParameterView, Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { ChoiceControl, commandLabel, FormControl } from '../live/command-control'
import { LiveObjectView } from '../live/live-object-view'
import type { ControlProps } from '../live/matching'
import { Receipt } from '../live/receipt'
import type { Live, Outcome } from '../live/use-live'

/*
 * 默认的按（docs/explanation/matching/defaults.rst 的“按的默认”）：按钮的名字是摘要行；设值器的当前值托起、悬停按下；
 * 只有一个单行文字参数的命令就在面板上输入，其余在按钮旁浮出小表单，撤不回来的先在对话框里确认；命令照声明顺序排，
 * 撤不回来的在末尾隔开；调用的结果写在面板底部那一行回执里。原子是 test/ui.tsx 的替身。
 */

const text: Shape = { kind: 'text', marks: [] }
const number: Shape = { kind: 'number', integer: true, marks: [] }
const parameter = (name: string, shape: Shape): ParameterView =>
  ({ name, title: null, description: null, kind: 'positional_or_keyword', variadic: false, required: true, hasDefault: false, optionsFrom: null, shape, schema: {} }) as ParameterView
const command = (name: string, extra: Partial<CommandView> = {}): CommandView =>
  ({
    name,
    description: null,
    explanation: null,
    returns: null,
    raises: [],
    irreversible: false,
    modifies: null,
    result: { kind: 'unknown', schema: null, marks: [] },
    parameters: [],
    caller: null,
    sets: null,
    kind: 'action',
    available: true,
    unavailable: null,
    ...extra,
  }) as CommandView
const live = (view: ObjectView | null = null): Live => ({
  objectId: 'probe',
  view,
  status: 'live',
  version: 1,
  life: null,
  invoke: async (): Promise<Outcome> => ({ ok: true, value: null }),
})
const control = (view: CommandView, extra: Partial<ControlProps> = {}) =>
  renderToStaticMarkup(<FormControl command={view} live={live()} run={async () => ({ ok: true, value: null })} triggerProps={{}} {...extra} />)

test('按钮的名字是摘要行，句末的句号不算；不按标点裁出第一个分句', () => {
  assert.equal(commandLabel(command('water', { description: '浇水，返回浇水后的湿度。' })), '浇水，返回浇水后的湿度')
  assert.equal(commandLabel(command('water', { description: 'Water the plant.' })), 'Water the plant')
  assert.equal(commandLabel(command('water')), 'water')
})

test('分段选项：当前值托起，悬停只按下；两者不是同一种底色；令牌取壳的，没有壳时回退到 shadcn 的标准令牌', () => {
  const mode: Shape = { kind: 'choice', values: ['auto', 'away'], source: null, marks: [] }
  const setter = command('set_mode', { kind: 'choice', parameters: [parameter('mode', mode)], modifies: ['mode'], sets: 'mode' })
  const html = renderToStaticMarkup(
    <ChoiceControl command={setter} live={live()} run={async () => ({ ok: true, value: null })} triggerProps={{}} field={{ name: 'mode', value: 'auto' } as never} />,
  )
  assert.match(html, /aria-checked:shadow-\[var\(--raise,0_0_0_1px_var\(--border\)\)\]/)
  assert.match(html, /hover:bg-\[var\(--press,var\(--muted\)\)\]/)
  assert.doesNotMatch(html, /aria-checked:bg-muted/)
})

test('只有一个单行文字参数：面板上一个输入框连着按钮，不打开浮层或对话框', () => {
  const ask = command('ask', { kind: 'form', description: '对伙伴说一句话。', parameters: [parameter('text', { ...text, examples: ['进度如何'] })] })
  const html = control(ask)
  assert.match(html, /data-form="ask"/)
  assert.match(html, /data-ui="input"[^>]*data-placeholder="进度如何"/)
  assert.doesNotMatch(html, /data-ui="popover|data-ui="dialog/)
  // 可以分行的文字放不进一行：照常是浮层表单。
  const note = command('note', { kind: 'form', parameters: [parameter('text', { ...text, format: 'multiline' })] })
  assert.match(control(note), /data-ui="popover"/)
})

test('其余带参数的命令在按钮旁的浮层里；表单头只写摘要行之后的解释', () => {
  const water = command('water', {
    kind: 'form',
    description: '浇水。',
    explanation: '多浇会烂根，\n看着湿度来。',
    parameters: [parameter('ml', number)],
  })
  const html = control(water)
  assert.match(html, /data-ui="popover"/)
  assert.doesNotMatch(html, /data-ui="dialog"/)
  assert.match(html, /data-ui="popover-description">多浇会烂根，看着湿度来。</)
  assert.doesNotMatch(html, /:param/)
  // 只有摘要行：表单头不再重复按钮的名字。
  assert.doesNotMatch(control(command('water', { kind: 'form', description: '浇水。', explanation: null, parameters: [parameter('ml', number)] })), /popover-description/)
})

test('撤不回来、带参数的命令先在对话框里确认', () => {
  const harvest = command('harvest', { kind: 'form', irreversible: true, description: '收获。', parameters: [parameter('note', text)] })
  const html = control(harvest)
  assert.match(html, /data-ui="dialog"/)
  assert.match(html, /收获？这件事撤不回来/)
})

test('命令照声明顺序，撤不回来的在末尾、与其余隔开；底部一直有回执那一行', () => {
  const view = {
    objectId: 'probe',
    name: 'Probe',
    description: null,
    version: 1,
    fields: [],
    commands: [command('harvest', { irreversible: true, description: '收获。' }), command('water', { description: '浇水。' }), command('prune', { description: '修剪。' })],
  } as unknown as ObjectView
  const html = renderToStaticMarkup(<LiveObjectView live={live(view)} />)
  const at = (name: string) => html.indexOf(`data-command="${name}"`)
  assert.ok(at('water') < at('prune') && at('prune') < at('harvest'))
  assert.ok(html.indexOf('data-apart') > at('prune') && html.indexOf('data-apart') < at('harvest'))
  assert.match(html, /<div data-receipt="true"[^>]*><\/div>/)
})

test('回执写出返回值、没有返回值时说完成、被拒时写原因', () => {
  const ok = renderToStaticMarkup(<Receipt call={{ label: '浇水', outcome: { ok: true, value: 42 }, result: number }} />)
  assert.match(ok, /浇水/)
  assert.match(ok, /42/)
  assert.match(renderToStaticMarkup(<Receipt call={{ label: '修剪', outcome: { ok: true, value: null }, result: number }} />), /完成/)
  const refused = renderToStaticMarkup(
    <Receipt call={{ label: '浇水', outcome: { ok: false, failure: 'local', status: 0, message: '水箱空了' }, result: number }} />,
  )
  assert.match(refused, /role="alert"[^>]*>水箱空了</)
})
