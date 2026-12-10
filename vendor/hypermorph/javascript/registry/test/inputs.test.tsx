import test from 'node:test'
import assert from 'node:assert/strict'
import type { CommandView, ParameterView, Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { ChoiceControl } from '../live/command-control'
import type { ControlProps } from '../live/matching'
import { ParameterInput } from '../live/parameter-input'

/*
 * 默认的填（docs/explanation/matching/defaults.rst 的“填的默认”）：填一个值的件用的是与看同一份声明。标题是输入框的名字，
 * 解释写在它下面，例子是占位的字，单位是输入框的后缀，每个取值的标题写在选项上、解释写在选项旁，可以分行的文字用多行
 * 输入框，标了文法的文字用代码编辑器。原子是 test/ui.tsx 的替身，输入类的替身写出交给它的那几项属性。
 */

const parameter = (shape: Shape, extra: Partial<ParameterView> = {}): ParameterView =>
  ({
    name: 'ml',
    title: null,
    description: null,
    kind: 'positional_or_keyword',
    variadic: false,
    required: true,
    hasDefault: false,
    optionsFrom: null,
    shape,
    schema: {},
    ...extra,
  }) as ParameterView
const html = (view: ParameterView, error: string | null = null) =>
  renderToStaticMarkup(<ParameterInput parameter={view} value={undefined} onChange={() => {}} onBlur={() => {}} inputRef={() => {}} error={error} />)
const number = (extra: Partial<Shape> = {}) => ({ kind: 'number', integer: true, marks: [], ...extra }) as Shape
const text = (extra: Partial<Shape> = {}) => ({ kind: 'text', marks: [], ...extra }) as Shape
const mode: Shape = {
  kind: 'choice',
  values: ['auto', 'away'],
  source: null,
  marks: [
    { mark: 'ValueTitles', values: { auto: '自动', away: '外出' } },
    { mark: 'ValueDescriptions', values: { away: '出门期间多浇一些' } },
  ],
}

test('标签是标题，不取解释；没有标题就是参数名', () => {
  const titled = html(parameter(number({ title: '浇水量' }), { title: '浇水量', description: '每次浇多少' }))
  assert.match(titled, /data-ui="label">浇水量</)
  assert.doesNotMatch(titled, /data-ui="label">每次浇多少/)
  assert.match(html(parameter(number(), { description: '每次浇多少' })), /data-ui="label">ml</)
})

test('解释写在输入框下面，输入框经 aria-describedby 先指解释、再指报错', () => {
  const described = html(parameter(text(), { description: '每次浇多少' }), '太多了')
  assert.match(described, /<p id="parameter-ml-description" class="text-sm text-muted-foreground">每次浇多少<\/p>/)
  assert.match(described, /data-aria-describedby="parameter-ml-description parameter-ml-error"/)
  assert.ok(described.indexOf('parameter-ml-description"') < described.indexOf('id="parameter-ml-error"'))
  const plain = html(parameter(text()))
  assert.doesNotMatch(plain, /aria-describedby/)
  // 报错落在预留的那一行（ui-projection.rst 的“表单”）：没有报错时它也在、空着，输入框不指向它。
  assert.match(plain, /<p id="parameter-ml-error" class="min-h-5 text-sm text-destructive"><\/p><\/div>$/)
})

test('没有默认值的参数名字旁有星号，读屏不念；有默认值的、开关不标', () => {
  assert.match(html(parameter(text())), /data-ui="label">ml<span aria-hidden="true" class="-ml-1 text-destructive">\*<\/span>/)
  assert.doesNotMatch(html(parameter(text(), { required: false, hasDefault: true })), /aria-hidden="true"/)
  assert.doesNotMatch(html(parameter({ kind: 'toggle', marks: [] } as Shape)), /aria-hidden="true"/)
})

test('例子是占位的字；一列值的例子每项一行', () => {
  assert.match(html(parameter(text({ examples: ['整理书架'] }))), /data-placeholder="整理书架"/)
  assert.match(html(parameter(number({ examples: [200] }))), /data-placeholder="200"/)
  const lines = html(parameter({ kind: 'collection', items: text(), marks: [], examples: [['a', 'b']] } as Shape))
  assert.match(lines, /data-placeholder="a\nb"/)
  assert.match(html(parameter({ kind: 'collection', items: text(), marks: [] } as Shape)), /data-placeholder="每行一项"/)
})

test('单位是数字框里的后缀；没有单位就是光秃秃的数字框', () => {
  const unit = html(parameter(number({ marks: [{ mark: 'Unit', unit: 'ml' }] })))
  assert.match(
    unit,
    /<span data-ui="input-group"><span data-ui="input-group-input" data-type="number"[^>]*><\/span><span data-ui="input-group-addon" data-align="inline-end"><span data-ui="input-group-text">ml<\/span><\/span><\/span>/,
  )
  const bare = html(parameter(number()))
  assert.match(bare, /data-ui="input" data-type="number"/)
  assert.doesNotMatch(bare, /input-group/)
})

test('选项写取值的标题，解释在选项旁；选择框关着时也写所选取值的标题', () => {
  const choice = html(parameter(mode))
  assert.match(choice, /data-ui="select-item"><span>外出<\/span><span class="text-muted-foreground">出门期间多浇一些<\/span>/)
  assert.match(choice, /data-ui="select-item"><span>自动<\/span><\/span>/)
  assert.match(choice, /data-items="\[\{&quot;value&quot;:&quot;auto&quot;,&quot;label&quot;:&quot;自动&quot;\}/)
})

test('标了文法的文字用代码编辑器；可以分行的文字用多行输入框', () => {
  // 编辑器在浏览器里挂上（服务端渲染只画出它的容器）；键盘与名字的行为由检查器的 e2e 验收。
  const code = html(parameter(text({ marks: [{ mark: 'Language', name: 'sql' }] })))
  assert.match(code, /data-code-input="sql"/)
  assert.doesNotMatch(code, /data-ui="textarea"/)
  assert.match(html(parameter(text({ format: 'multiline' }))), /data-ui="textarea"/)
  assert.match(html(parameter(text())), /data-ui="input"/)
})

test('参数的名字在带 id 的标签上，输入框经 aria-labelledby 指向它：不是原生输入框的件照它得到名字', () => {
  // 有默认值的参数：标签里只有名字（必填的星号见上面那条）。
  const markup = html(parameter(text(), { title: '代码', required: false, hasDefault: true }))
  assert.match(markup, /<span data-ui="label">代码<\/span>/)
  assert.match(markup, /data-ui="input"[^>]*data-aria-labelledby="parameter-ml-label"/)
})

test('设值器的选项写取值的标题，提交的仍是原来的取值', () => {
  const command = {
    name: 'set_mode',
    description: '换照料方式',
    explanation: null,
    returns: null,
    raises: [],
    irreversible: false,
    modifies: ['mode'],
    parameters: [parameter(mode, { name: 'mode' })],
    kind: 'choice',
    available: true,
    unavailable: null,
  } as unknown as CommandView
  const props = { command, live: {}, run: async () => {}, triggerProps: {} } as unknown as ControlProps
  const buttons = renderToStaticMarkup(<ChoiceControl {...props} />)
  assert.match(buttons, /data-ui="button">自动</)
  assert.match(buttons, /data-ui="button">外出</)
  assert.doesNotMatch(buttons, />away</)
})
