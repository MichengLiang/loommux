import type { CommandView, FieldView, Mark, ParameterView, Shape } from '@hypermorph/view'

/*
 * 一个字段或一条命令的来历：声明处关于它说过的话（字段的标识符、标题、解释、类型的名字、约束、标记、留存；命令的
 * 标识符、说明、参数、调用者、改动的字段、撤不回来），以及它由表里哪一项画出（docs/explanation/matching/
 * inspector.rst 的“每一行说得出自己的来历”）。
 *
 * 声明处的那几句与 clients/help.py 是同一套说法的两份渲染：help 写给模型（_declared_parts、_type_name、
 * field_lifecycle、command_help），这里写给看页面的人，措辞逐字相同，改一处要改另一处。句子不进描述，描述只交事实
 * （ui-projection 的“渲染分两层”）。“没有标记”与“由……画出”只在页面上说：写的人看着一个朴素的值，要知道缺的是
 * 哪一句、换画法该改表里哪一项；模型读 help 时没有屏幕要换。
 */

export interface Provenance {
  name: string
  title: string | null
  description: string | null
  /** 类型的名字、约束与标记，照 help 的顺序用“；”连起来；一个标记也没有时以“没有标记”结尾。 */
  facts: string
  lifecycle: string | null
  drawn: string
}

/** 一行的值由谁画：按成员名替换的一处、画在值位置的设值器，或经查找链找到的表项（可空的外壳接着它的取值）。 */
export type Drawer =
  | { by: 'components'; name: string }
  | { by: 'controls'; kind: string; setter: string }
  | { by: 'values'; keys: readonly string[] }

export function provenanceOf(field: FieldView, drawer: Drawer): Provenance {
  // 可空的外壳上的名字与标记已经合进它的取值（view.rst），说话照取值说。
  const core = field.shape.kind === 'optional' ? field.shape.inner : field.shape
  const named = typeNameOf(core)
  const facts = [...(named === null ? [] : [named]), ...declaredFacts(field.name, field.shape)]
  if (core.marks.length === 0) facts.push('没有标记')
  return {
    name: field.name,
    title: field.title,
    description: field.description,
    facts: facts.join('；'),
    lifecycle: lifecycleOf(field),
    drawn: drawnText(drawer),
  }
}

export interface CommandProvenance {
  name: string
  /** docstring 的摘要行，与之后的解释（去掉 reST 字段，由 command-control 的 explanation 取出）。 */
  summary: string | null
  explanation: string | null
  /** “取值约束：”下面每个参数一行，照 help 写：``ml（浇水量）: 一次浇多少。10 ≤ ml ≤ 500；单位 ml``。没有话的参数不列。 */
  parameters: string[]
  caller: string | null
  modifies: string | null
  irreversible: string | null
  drawn: string
}

/**
 * 一条命令的来历。参数的话照 help 的 _parameter_line 写，只有一处不同：help 里 ``:param:`` 已经写在上面的 docstring
 * 里，参数行就不重复它；页面不念 docstring 的 reST 字段，所以参数行总带着它的解释。
 */
export function commandProvenanceOf(command: CommandView, explanation: string | null): CommandProvenance {
  const parameters = command.parameters.flatMap((parameter) => {
    const words = said(parameter.description, parameterFacts(parameter))
    if (parameter.title === null && words === '') return []
    const label = parameter.title === null ? parameter.name : `${parameter.name}（${parameter.title}）`
    return [words === '' ? label : `${label}: ${words}`]
  })
  const caller = command.caller
  const rule = caller === null ? '' : said(null, parameterFacts(caller))
  return {
    name: command.name,
    summary: command.description,
    explanation,
    parameters,
    // 签名里没有这个参数，只读签名会以为没有人被记下，或者想自己把名字传进去。
    caller: caller === null ? null : `这条命令记下是谁按的：${caller.name} 由连接声明的调用者填入，不在参数里传${rule === '' ? '' : `（${rule}）`}。`,
    modifies:
      command.modifies === null ? null : command.modifies.length === 0 ? '这条命令不改动对象的状态。' : `这条命令只改动 ${command.modifies.join('、')}。`,
    irreversible: command.irreversible ? '这条命令撤不回来：执行以前先确认。' : null,
    drawn: `由 controls.${command.kind} 画出`,
  }
}

// 解释是写的人的原话，自带句末标点时不再补（与 help.py 的 _said 同一条规矩）。
const SENTENCE_END = /[。！？.!?]$/

/** 解释与事实连成一段：解释是一句原话，事实之间用“；”；解释没有句末标点时补一个“。”再接事实（help.py 的 _said）。 */
function said(description: string | null, facts: readonly string[]): string {
  const rest = facts.join('；')
  if (description === null || description === '' || rest === '') return description || rest
  return `${description}${SENTENCE_END.test(description) ? '' : '。'}${rest}`
}

/** 来历念成一段话：读屏器把它读作展签的描述。一句接一句，前一句没有句末标点才补一个“。”。 */
export function spoken(told: Provenance): string {
  const head = told.title === null ? told.name : `${told.name}（${told.title}）`
  return sentences([head, told.description, told.facts, told.lifecycle, told.drawn])
}

/** 命令的来历念成一段话：读屏器经触发元素的 aria-describedby 读到它。不可用的原因另有自己的一份，不在这里。 */
export function spokenCommand(told: CommandProvenance): string {
  const constraints = told.parameters.length === 0 ? null : `取值约束：${sentences(told.parameters)}`
  return sentences([told.name, told.summary, told.explanation, constraints, told.caller, told.modifies, told.irreversible, told.drawn])
}

function sentences(lines: readonly (string | null)[]): string {
  return lines
    .filter((line) => line !== null)
    .reduce((joined, line) => (joined === '' ? line : `${joined}${SENTENCE_END.test(joined) ? '' : '。'}${line}`), '')
}

/*
 * 字段的生命周期写成一句话，例如“活过进程，最多丢最近 2 秒；内存里只留最后 100 条”。没有声明 Kept 时为 null：
 * 它只活在这一次打开里。
 */
export function lifecycleOf(field: FieldView): string | null {
  if (field.kept === null) return null
  const death = field.kept.survives === 'power' ? '活过断电' : '活过进程'
  const loss = field.kept.mayLose === 0 ? '看见就写' : `最多丢最近 ${field.kept.mayLose} 秒`
  const resident = field.resident === null ? '' : `；内存里只留最后 ${field.resident.last} 条`
  return `${death}，${loss}${resident}`
}

function drawnText(drawer: Drawer): string {
  switch (drawer.by) {
    case 'components':
      return `由 components.${drawer.name} 画出`
    case 'controls':
      return `由 controls.${drawer.kind} 画出（设值器 ${drawer.setter}）`
    case 'values': {
      const [first, ...inner] = drawer.keys
      return [`由 ${first} 画出`, ...inner.map((key) => `取值由 ${key} 画出`)].join('，')
    }
  }
}

/** 值的类型在领域里叫什么：起了名字的类型就是它；成员起了名字的集合与映射说“X 的列表”“X 的映射”。 */
function typeNameOf(shape: Shape): string | null {
  if (shape.name !== undefined) return shape.name
  if (shape.kind === 'collection' && shape.items.name !== undefined) return `${shape.items.name} 的列表`
  if (shape.kind === 'mapping' && shape.values.name !== undefined) return `${shape.values.name} 的映射`
  return null
}

/** 一处值声明处的事实：约束、键叫什么、单位、文法、取值的话、标记（help 的 _declared_parts，解释另说）。 */
function declaredFacts(name: string, shape: Shape): string[] {
  const core = shape.kind === 'optional' ? shape.inner : shape
  // 映射的键上说过标题时念“键是 编号”（help 的 _mapping_key）；没说时不猜。
  const keyed = core.kind === 'mapping' && core.keys.title !== undefined ? [`键是 ${core.keys.title}`] : []
  return [...constraintsOf(name, shape, core.marks), ...keyed, ...markWordsOf(core.marks)]
}

/** 参数的事实：OptionsFrom 的取值随状态，只说来源（help 的 _parameter_parts）；视图模型已把这样的参数画成 choice。 */
function parameterFacts(parameter: ParameterView): string[] {
  if (parameter.optionsFrom === null) return declaredFacts(parameter.name, parameter.shape)
  const core = parameter.shape.kind === 'optional' ? parameter.shape.inner : parameter.shape
  // None 表示不选，Runtime 不拿它比较集合；不说出来，读的人会以为必须选一个。
  const none = parameter.shape.kind === 'optional' ? '，或者 None' : ''
  return [...markWordsOf(core.marks), `取值来自状态字段 ${parameter.optionsFrom}${none}`]
}

function constraintsOf(name: string, shape: Shape, marks: readonly Mark[]): string[] {
  switch (shape.kind) {
    case 'optional': {
      // 只有内层另有约束时，才需要说明 None 不受它约束。
      const inner = constraintsOf(name, shape.inner, marks)
      return inner.length > 0 ? [...inner, '可以是 None'] : []
    }
    case 'range':
    case 'number':
      return present([boundsOf(name, shape), shape.multipleOf === undefined ? null : `是 ${shape.multipleOf} 的倍数`])
    case 'text':
      return present([
        rangeText('长度', shape.minLength, shape.maxLength),
        shape.pattern === undefined ? null : `匹配 ${shape.pattern}`,
        shape.format === 'multiline' ? '可以分行' : null,
      ])
    case 'choice':
      return [choicesOf(shape.values, marks)]
    default:
      return []
  }
}

function boundsOf(name: string, shape: Extract<Shape, { kind: 'range' | 'number' }>): string | null {
  const lower = shape.minimum !== undefined ? `${shape.minimum} ≤ ` : shape.exclusiveMinimum !== undefined ? `${shape.exclusiveMinimum} < ` : ''
  const upper = shape.maximum !== undefined ? ` ≤ ${shape.maximum}` : shape.exclusiveMaximum !== undefined ? ` < ${shape.exclusiveMaximum}` : ''
  return lower || upper ? `${lower}${name}${upper}` : null
}

function rangeText(label: string, low: number | undefined, high: number | undefined): string | null {
  if (low !== undefined && high !== undefined) return `${label} ${low} 到 ${high}`
  if (low !== undefined) return `${label}至少 ${low}`
  if (high !== undefined) return `${label}至多 ${high}`
  return null
}

/** 取值的列表；取值声明过标题与解释时跟在各自后面：``'auto' 自动（按湿度自己浇）``。 */
function choicesOf(values: readonly unknown[], marks: readonly Mark[]): string {
  const words = (name: string) => (marks.find(({ mark }) => mark === name)?.values ?? {}) as Record<string, string>
  const titles = words('ValueTitles')
  const explanations = words('ValueDescriptions')
  const worded = (value: unknown) => {
    // ValueTitles 的键按 JSON 对象的键写：Literal[1, 2] 的键是 "1"、"2"。
    const key = typeof value === 'string' ? value : JSON.stringify(value)
    const titled = Object.hasOwn(titles, key) ? `${pythonRepr(value)} ${titles[key]}` : pythonRepr(value)
    return Object.hasOwn(explanations, key) ? `${titled}（${explanations[key]}）` : titled
  }
  return `取值 ${values.map(worded).join(' | ')}`
}

function markWordsOf(marks: readonly Mark[]): string[] {
  return marks.flatMap(({ mark, ...fields }) => {
    switch (mark) {
      case 'Unit':
        return [`单位 ${String(fields.unit)}`]
      case 'Language':
        return [`用 ${String(fields.name)} 写`]
      // 取值的标题与解释已经跟在各个取值后面。
      case 'ValueTitles':
      case 'ValueDescriptions':
        return []
      default:
        return [`${mark}(${Object.entries(fields).map(([key, value]) => `${key}=${pythonRepr(value)}`).join(', ')})`]
    }
  })
}

/** help 用 Python 的 repr 写取值与标记的字段；页面照它写，两边念出来是同一个字。 */
function pythonRepr(value: unknown): string {
  if (typeof value === 'string') return `'${value}'`
  if (value === true) return 'True'
  if (value === false) return 'False'
  if (value === null) return 'None'
  return JSON.stringify(value)
}

function present(texts: (string | null)[]): string[] {
  return texts.filter((text) => text !== null)
}
