import test from 'node:test'
import assert from 'node:assert/strict'
import type { CommandView, FieldView, ParameterView, Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { LiveObjectView, type LiveObjectViewProps } from '../live/live-object-view'
import { type ControlProps, defaultMatching, type Matching, MatchingProvider } from '../live/matching'
import { provenanceOf, spoken } from '../live/provenance'

/*
 * 展签说出来历（docs/explanation/matching/inspector.rst 的“每一行说得出自己的来历”）：声明处说过的话照 help 的
 * 措辞（clients/help.py），再加上由表里哪一项画出。原子是 test/ui.tsx 的替身，浮层的内容就画在展签后面。
 */

const number = (extra: Partial<Shape> = {}) => ({ kind: 'number', integer: false, marks: [], ...extra }) as Shape
const field = (extra: Partial<FieldView>): FieldView =>
  ({ name: 'temperature', title: null, description: null, updateMode: 'replace', shape: number(), kept: null, resident: null, modifiedBy: [], setter: null, value: 22.6, ...extra }) as FieldView

const panel = (fields: FieldView[], options: { matching?: Matching; commands?: CommandView[] } & Partial<LiveObjectViewProps> = {}) => {
  const { matching, commands = [], ...props } = options
  const view = <LiveObjectView provenance live={{ objectId: 'x', status: 'live', view: { objectId: 'x', name: 'X', description: null, version: 1, fields, commands } } as never} {...props} />
  return renderToStaticMarkup(matching ? <MatchingProvider value={matching}>{view}</MatchingProvider> : view)
}

const ENTITIES: Record<string, string> = { '&#x27;': "'", '&quot;': '"', '&lt;': '<', '&gt;': '>', '&amp;': '&' }

/** 浮层里的几行字，去掉标签、还原实体：来历的每一行是一个 span，其后依次闭合来历本身与浮层替身。 */
const told = (markup: string) =>
  [...(markup.match(/data-provenance="[^"]*">(.*?<\/span>)<\/span><\/span>/)?.[1] ?? '').matchAll(/<span>(.*?)<\/span>/g)].map(([, line]) =>
    line.replace(/<[^>]+>/g, '').replace(/&#x27;|&quot;|&lt;|&gt;|&amp;/g, (entity) => ENTITIES[entity]),
  )

test('不开时不说来历：应用的页面照旧只在悬停处给解释', () => {
  const markup = renderToStaticMarkup(
    <LiveObjectView live={{ objectId: 'x', status: 'live', view: { objectId: 'x', name: 'X', description: null, version: 1, fields: [field({})], commands: [] } } as never} />,
  )
  assert.doesNotMatch(markup, /data-provenance/)
  assert.doesNotMatch(markup, /画出/)
})

test('朴素的数说出它是谁、没有标记、由 number 画出：写的人知道该回哪一行补哪一句', () => {
  const markup = panel([field({})])
  assert.deepEqual(told(markup), ['temperature', '没有标记', '由 number 画出'])
  assert.match(markup, /<code class="font-mono">temperature<\/code>/)
})

test('约束、单位、取值的话、类型的名字与留存照 help 的措辞', () => {
  const moisture = field({
    name: 'moisture',
    title: '土壤湿度',
    shape: number({ integer: true, minimum: 0, maximum: 100, marks: [{ mark: 'Unit', unit: '%' }] } as Partial<Shape>),
    value: 42,
  })
  assert.deepEqual(told(panel([moisture])), ['moisture（土壤湿度）', '0 ≤ moisture ≤ 100；单位 %', '由 number 画出'])

  const mode = field({
    name: 'mode',
    title: '照料方式',
    description: '园丁照它决定浇不浇。',
    kept: { survives: 'process', mayLose: 0 },
    shape: {
      kind: 'choice',
      name: 'Mode',
      values: ['auto', 'manual'],
      source: null,
      marks: [
        { mark: 'ValueTitles', values: { auto: '自动', manual: '手动' } },
        { mark: 'ValueDescriptions', values: { auto: '按湿度自己浇' } },
      ],
    },
    value: 'auto',
  })
  assert.deepEqual(told(panel([mode])), [
    'mode（照料方式）',
    '园丁照它决定浇不浇。',
    "Mode；取值 'auto' 自动（按湿度自己浇） | 'manual' 手动",
    '活过进程，看见就写',
    '由 choice 画出',
  ])

  const tasks = field({ name: 'tasks', shape: { kind: 'collection', items: { kind: 'record', name: 'Task', fields: [], marks: [] }, marks: [] }, value: [] })
  assert.equal(told(panel([tasks]))[1], 'Task 的列表；没有标记')

  const checklist = field({
    name: 'tasks',
    shape: { kind: 'mapping', name: 'Checklist', keys: { kind: 'text', name: 'TaskId', title: '编号', marks: [] }, values: { kind: 'record', name: 'Task', fields: [], marks: [] }, marks: [] },
    value: {},
  })
  assert.equal(told(panel([checklist]))[1], 'Checklist；键是 编号；没有标记')

  const price = field({ name: 'price', shape: number({ marks: [{ mark: 'Currency', code: 'CNY' }] }), value: 12.5 })
  assert.deepEqual(told(panel([price])).slice(1), ["Currency(code='CNY')", '由 number 画出'])
})

test('由表里哪一项画出：应用点了名的、按成员名替换的、画在值位置的设值器、可空的外壳与它的取值', () => {
  const price = field({ name: 'price', shape: number({ name: 'Price', marks: [{ mark: 'Currency', code: 'CNY' }] }), value: 12.5 })
  const Money = () => <b>¥</b>
  assert.equal(told(panel([price], { matching: { ...defaultMatching, values: { ...defaultMatching.values, Currency: Money } } })).at(-1), '由 Currency 画出')
  assert.equal(told(panel([price], { matching: { ...defaultMatching, values: { ...defaultMatching.values, Price: Money } } })).at(-1), '由 Price 画出')

  assert.equal(told(panel([field({})], { components: { temperature: () => <b /> } })).at(-1), '由 components.temperature 画出')

  const mode: Shape = { kind: 'choice', values: ['auto', 'away'], source: null, marks: [] }
  const setter = {
    name: 'set_mode',
    description: null,
    explanation: null,
    returns: null,
    raises: [],
    irreversible: false,
    modifies: ['mode'],
    sets: 'mode',
    result: { kind: 'unknown', schema: null, marks: [] },
    parameters: [{ name: 'mode', title: null, description: null, kind: 'positional_or_keyword', variadic: false, required: true, hasDefault: false, optionsFrom: null, shape: mode, schema: {} }],
    caller: null,
    kind: 'choice',
    available: true,
    unavailable: null,
  } as CommandView
  const withSetter = panel([field({ name: 'mode', shape: mode, setter: 'set_mode', value: 'auto' })], { commands: [setter] })
  assert.equal(told(withSetter).at(-1), '由 controls.choice 画出（设值器 set_mode）')

  const nullable = field({ name: 'nullable', shape: { kind: 'optional', inner: number({ integer: true, minimum: 0 } as Partial<Shape>), marks: [] }, value: null })
  assert.deepEqual(told(panel([nullable])).slice(1), ['0 ≤ nullable；可以是 None；没有标记', '由 optional 画出，取值由 number 画出'])
})

test('读屏器读到的是同一段来历，一句接一句', () => {
  assert.equal(spoken(provenanceOf(field({ title: '气温' }), { by: 'values', keys: ['number'] })), 'temperature（气温）。没有标记。由 number 画出')
  // 解释是写的人的原话：自带句号就直接接下一句，不念成“。。”；没有句号补一个（与 help 的解释同一条规矩）。
  const values = { by: 'values', keys: ['number'] } as const
  assert.equal(spoken(provenanceOf(field({ description: '离地一米处的读数。' }), values)), 'temperature。离地一米处的读数。没有标记。由 number 画出')
  assert.equal(spoken(provenanceOf(field({ description: '离地一米处的读数' }), values)), 'temperature。离地一米处的读数。没有标记。由 number 画出')
})

const parameter = (name: string, extra: Partial<ParameterView> = {}): ParameterView =>
  ({ name, title: null, description: null, kind: 'positional_or_keyword', variadic: false, required: true, hasDefault: false, optionsFrom: null, shape: number(), schema: {}, ...extra }) as ParameterView
const command = (name: string, extra: Partial<CommandView> = {}): CommandView =>
  ({
    name,
    description: null,
    explanation: null,
    returns: null,
    raises: [],
    irreversible: false,
    modifies: null,
    sets: null,
    result: { kind: 'unknown', schema: null, marks: [] },
    parameters: [],
    caller: null,
    kind: 'action',
    available: true,
    unavailable: null,
    ...extra,
  }) as CommandView

/** 命令那一格浮层里的几行字（去掉标签、还原实体）；“取值约束：”下的参数行各算一行。 */
const toldCommand = (markup: string, name: string) => {
  const start = markup.indexOf(`data-provenance="${name}"`)
  // 截到最后一行自己的闭合标签为止，其后依次闭合来历本身与浮层替身。
  const body = markup.slice(start, markup.indexOf('</span></span></span>', start) + '</span>'.length)
  return [...body.matchAll(/<(?:code|span)[^>]*>([^<]+)</g)].map(([, line]) => line.replace(/&#x27;|&quot;|&lt;|&gt;|&amp;/g, (entity) => ENTITIES[entity]))
}

test('命令的来历照 help 的句子：说明、取值约束、调用者、改动、撤不回来，再加由 controls 里哪一项画出', () => {
  const water = command('water', {
    description: '浇水。',
    explanation: '多浇会烂根，看着湿度来。',
    kind: 'form',
    modifies: ['moisture'],
    parameters: [
      parameter('ml', { title: '浇水量', description: '一次浇多少', shape: number({ integer: true, minimum: 10, maximum: 500, marks: [{ mark: 'Unit', unit: 'ml' }] } as Partial<Shape>) }),
      parameter('note', { shape: { kind: 'text', marks: [] } }),
    ],
  })
  assert.deepEqual(toldCommand(panel([], { commands: [water] }), 'water'), [
    'water',
    '浇水。',
    '多浇会烂根，看着湿度来。',
    '取值约束：',
    // 页面读的解释里没有 :param，参数行总带着它的解释；什么都没说的 note 不列（与 help 相同）。
    'ml（浇水量）: 一次浇多少。10 ≤ ml ≤ 500；单位 ml',
    '这条命令只改动 moisture。',
    '由 controls.form 画出',
  ])

  const harvest = command('harvest', { irreversible: true, modifies: [], caller: parameter('by', { shape: { kind: 'text', minLength: 1, marks: [] } as Shape }) })
  assert.deepEqual(toldCommand(panel([], { commands: [harvest] }), 'harvest').slice(1), [
    '这条命令记下是谁按的：by 由连接声明的调用者填入，不在参数里传（长度至少 1）。',
    '这条命令不改动对象的状态。',
    '这条命令撤不回来：执行以前先确认。',
    '由 controls.action 画出',
  ])

  const plans = command('open_plan', { kind: 'choice', parameters: [parameter('plan_id', { optionsFrom: 'plans', shape: { kind: 'choice', values: ['a'], source: 'plans', marks: [] } })] })
  assert.ok(toldCommand(panel([], { commands: [plans] }), 'open_plan').includes('plan_id: 取值来自状态字段 plans'))
})

test('命令此刻不可用时，原因是来历的最后一行；不说来历时浮层只有原因', () => {
  const prune = command('prune', { available: false, unavailable: '还没长到要修剪的时候' })
  assert.equal(toldCommand(panel([], { commands: [prune] }), 'prune').at(-1), '此刻不可用：还没长到要修剪的时候')
  const plain = renderToStaticMarkup(
    <LiveObjectView live={{ objectId: 'x', status: 'live', view: { objectId: 'x', name: 'X', description: null, version: 1, fields: [], commands: [prune] } } as never} />,
  )
  assert.doesNotMatch(plain, /data-provenance/)
  assert.match(plain, /tooltip-content">还没长到要修剪的时候</)
})

test('读屏器也读得到命令的来历：触发元素的 aria-describedby 指向常驻的原因与来历；没有描述时不带', () => {
  // 应用自己的控件从 triggerProps 拿到这包属性、摊在按下的那个元素上；默认控件也是这样做的。
  const Trigger = ({ triggerProps }: ControlProps) => <button {...triggerProps} />
  const matching = { ...defaultMatching, controls: { ...defaultMatching.controls, action: Trigger } }
  const prune = command('prune', { description: '修剪枝叶。', available: false, unavailable: '还没长到要修剪的时候' })
  const markup = panel([], { matching, commands: [prune] })
  assert.match(markup, /<button aria-disabled="true"/)
  const ids = (markup.match(/aria-describedby="([^"]+)"/)?.[1] ?? '').split(' ')
  const text = (id: string) => markup.match(new RegExp(`id="${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}"[^>]*>([^<]*)<`))?.[1]
  assert.equal(ids.length, 2)
  assert.equal(text(ids[0]), '还没长到要修剪的时候')
  assert.equal(text(ids[1]), 'prune。修剪枝叶。由 controls.action 画出')

  const quiet = panel([], { matching, commands: [command('add')], provenance: false })
  assert.match(quiet, /<button><\/button>/)
})
