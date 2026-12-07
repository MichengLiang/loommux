import type { CommandView, ParameterView, Shape } from '@hypermorph/view'
import Ajv2020, { type ErrorObject, type ValidateFunction } from 'ajv/dist/2020.js'

/*
 * 提交之前检查参数，并把违规说成一句话（docs/explanation/ui-projection.rst 的“表单：提交之前说出值哪里不对”）。
 *
 * 规则只写在 Python 的参数注解里；描述把它作为 JSON Schema 交给页面，这里用 ajv 执行同一份 schema。Runtime 仍是
 * 唯一的权威：这里多拦下一个合法的值，人就提交不了 Runtime 本会接受的东西，少拦一个只是晚一步由 Runtime 说出。
 * 所以拿不准的地方一律放行，交给 Runtime。
 *
 * ajv 的报错与 Runtime 拒绝时交来的违规（错误信封 data.violations，Python 的 hypermorph.Violation）用同一套词：
 * 参数里的路径、JSON Schema 关键字、关键字的值。violationText 把这套结构写成句子，两边交给它，提交前后说同一句话。
 * 检查不依赖表单库：要检查的值可能来自人和模型轮流动手的共享对象状态，不来自表单。
 */

/** 一个值哪里不合注解；与 Python 的 ``hypermorph.Violation`` 同形，Runtime 拒绝参数时交来的也是它。 */
export interface Violation {
  /** 从参数名起的路径；可变参数接着是下标或键，再往下是值内部的字段名、下标或键。参数整个没给时为空。 */
  path: (string | number)[]
  /** JSON Schema 关键字；领域自己写的校验器与译不成关键字的失败为 null，照 ``message`` 说。 */
  keyword: string | null
  /** 关键字的值：边界类是 ``{limit}``，``pattern`` 是 ``{pattern}``，``type`` 是 ``{type}``，``required`` 是 ``{missingProperty}``…… */
  params: Record<string, unknown>
  /** 原话：Runtime 交来的是 Python 一侧的那句（领域校验器的就是领域作者写的话），这里交的是 ajv 的那句。 */
  message: string
}

// 描述里的 pattern 是 Python 一侧（pydantic 用 Rust 的正则）的写法。\d、\w、\b 在那边认所有文字的数字与字母，在
// JavaScript 里只认 ASCII，ajv 会拦下 Runtime 接受的值；(?P<n>…)、\A…\z 这类写法 JavaScript 编译不了。两种都放行。
const PASS = { test: () => true }
const lenientRegExp = Object.assign(
  (pattern: string, flags: string) => {
    if (/\\[dwbDWB]/.test(pattern)) return PASS
    try {
      return new RegExp(pattern, flags)
    } catch {
      return PASS
    }
  },
  { code: 'lenientRegExp' },
)

// format 不查：pydantic 收不带时区的日期时间，ajv 的 date-time 不收；Runtime 会说出日期写错了。
const ajv = new Ajv2020({ allErrors: true, strict: false, validateFormats: false, code: { regExp: lenientRegExp } })
// set 参数的 schema 写着 uniqueItems，pydantic 却收下重复的值（集合自己去重），ajv 会拒绝。
ajv.removeKeyword('uniqueItems')

// 参数的 schema 在同一份描述里是同一个对象（ParameterView.schema），编译一次。每个参数各编一份：拼成一份时，
// 一处编不过，整张表单就失去提示；编不过的那一个参数交给 Runtime，记为 null。
const compiled = new WeakMap<object, ValidateFunction | null>()

function validatorOf(schema: unknown): ValidateFunction | null {
  if (schema === null || typeof schema !== 'object') return null
  let validate = compiled.get(schema)
  if (validate === undefined) {
    try {
      validate = ajv.compile(schema)
    } catch {
      validate = null
    }
    compiled.set(schema, validate)
  }
  return validate
}

/** 按命令此刻的视图检查按名字的参数值；``undefined`` 表示没给，没有默认值的参数没给是 ``required``。 */
export function validateCommand(command: CommandView, values: Record<string, unknown>): Violation[] {
  return command.parameters.flatMap((parameter) => checkParameter(parameter, values[parameter.name]))
}

/**
 * 按 JSON 填的地方（映射、元组、说不出形状的值）写下的字还不是 JSON：输入框交出它，检查说出来，表单不交。
 * 它不是一个值，不拿去对 schema：一个映射参数收到任何对象都可能合格，写坏的字就会被当成“一组字段”放过去。
 */
export class UnparsedJson {
  readonly text: string
  readonly reason: string

  constructor(text: string, reason: string) {
    this.text = text
    this.reason = reason
  }
}

function checkParameter(parameter: ParameterView, value: unknown): Violation[] {
  if (value === undefined) {
    if (!parameter.required) return []
    return [{ path: [], keyword: 'required', params: { missingProperty: parameter.name }, message: `${parameter.name} is required` }]
  }
  const unparsed = findUnparsed(value, [parameter.name])
  if (unparsed !== null) return [unparsed]
  let items: [(string | number)[], unknown][] = [[[parameter.name], value]]
  if (parameter.kind === 'var_positional' && Array.isArray(value)) {
    items = value.map((item, index) => [[parameter.name, index], item])
  } else if (parameter.kind === 'var_keyword' && isRecord(value)) {
    items = Object.entries(value).map(([key, item]) => [[parameter.name, key], item])
  }
  return items.flatMap(([path, item]) => [...schemaViolations(parameter, path, item), ...optionViolations(parameter, path, item)])
}

function schemaViolations(parameter: ParameterView, path: (string | number)[], value: unknown): Violation[] {
  const validate = validatorOf(parameter.schema)
  if (validate === null || validate(value)) return []
  return relevant(validate.errors ?? []).map((error) => violationOf(path, error))
}

// 可以是 None 的类型写成 anyOf：ajv 除了真正的那一条，还报 anyOf 本身与 null 分支的 type；pydantic 只报那一条。
function relevant(errors: ErrorObject[]): ErrorObject[] {
  const unions = new Set(errors.filter((error) => error.keyword === 'anyOf').map((error) => error.instancePath))
  return errors.filter(
    (error) => error.keyword !== 'anyOf' && !(unions.has(error.instancePath) && error.keyword === 'type' && error.params.type === 'null'),
  )
}

function violationOf(path: (string | number)[], error: ErrorObject): Violation {
  const inside = error.instancePath === '' ? [] : error.instancePath.slice(1).split('/').map((part) => part.replaceAll('~1', '/').replaceAll('~0', '~'))
  const params = error.params as Record<string, unknown>
  const message = error.message ?? error.keyword
  switch (error.keyword) {
    case 'minimum':
    case 'maximum':
    case 'exclusiveMinimum':
    case 'exclusiveMaximum':
    case 'minLength':
    case 'maxLength':
    case 'minItems':
    case 'maxItems':
      return { path: [...path, ...inside], keyword: error.keyword, params: { limit: params.limit }, message }
    case 'enum':
    case 'const':
      return { path: [...path, ...inside], keyword: 'enum', params: {}, message }
    default:
      // pattern、multipleOf、type、required、additionalProperties 的值本来就与 Runtime 同名。
      return { path: [...path, ...inside], keyword: error.keyword, params, message }
  }
}

// OptionsFrom 的取值随状态，不在 schema 里；视图每一帧从状态取，与 Runtime 执行时查的是同一个字段。
function optionViolations(parameter: ParameterView, path: (string | number)[], value: unknown): Violation[] {
  if (parameter.optionsFrom === null) return []
  const shape: Shape = parameter.shape.kind === 'optional' ? parameter.shape.inner : parameter.shape
  // 可以是 None 时 None 表示不选，不拿它比较集合，与 Runtime 一样。
  if (shape.kind !== 'choice' || (value === null && parameter.shape.kind === 'optional')) return []
  if (shape.values.some((option) => option === value)) return []
  return [{ path, keyword: 'enum', params: {}, message: `${JSON.stringify(value)} is not one of the current ${shape.source}` }]
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

/** 值里第一处还不是 JSON 的字（一列记录里某一项的某个字段也可能是按 JSON 填的）。 */
function findUnparsed(value: unknown, path: (string | number)[]): Violation | null {
  if (value instanceof UnparsedJson) return { path, keyword: null, params: {}, message: `不是 JSON：${value.reason}` }
  const entries: [string | number, unknown][] = Array.isArray(value) ? value.map((item, index) => [index, item]) : isRecord(value) ? Object.entries(value) : []
  for (const [key, item] of entries) {
    const found = findUnparsed(item, [...path, key])
    if (found !== null) return found
  }
  return null
}

/** 违规落在哪个参数上：路径的第一节；参数整个没给时是那个参数。 */
export function violationField(violation: Violation): string | null {
  const [first] = violation.path
  if (typeof first === 'string') return first
  return violation.keyword === 'required' && typeof violation.params.missingProperty === 'string' ? violation.params.missingProperty : null
}

const TYPES: Record<string, string> = { integer: '整数', number: '数', string: '文字', boolean: '是或否', array: '一列值', object: '一组字段', null: '空' }
const FORMATS: Record<string, string> = { date: '日期', 'date-time': '日期时间', time: '时刻', duration: '时长', uuid: 'UUID', uri: '网址' }

type RecordField = Extract<Shape, { kind: 'record' }>['fields'][number]

/**
 * 参数里面的那一节，照参数的形状用标题说：一列的成员是“第 N 项”，元组的成员是“第 N 个”，记录的字段与映射的键写在
 * 「」里，记录的字段写它的标题（docs/explanation/matching/defaults.rst 的“结构的值”）。走到形状说不出的地方，余下的
 * 照路径原样接上。路径里的下标可能是数（Runtime 交来的）也可能是数字的字（ajv 的 instancePath）。
 */
function placeOf(shape: Shape, path: (string | number)[]): { words: string[]; at: Shape | null } {
  const words: string[] = []
  let at: Shape | null = shape
  for (const step of path) {
    while (at?.kind === 'optional') at = at.inner
    const index = typeof step === 'number' ? step : /^\d+$/.test(step) ? Number(step) : null
    if (at?.kind === 'collection' && index !== null) {
      words.push(`第 ${index + 1} 项`)
      at = at.items
    } else if (at?.kind === 'tuple' && index !== null) {
      words.push(`第 ${index + 1} 个`)
      at = at.items[index] ?? null
    } else if (at?.kind === 'record') {
      const field: RecordField | undefined = at.fields.find((item) => item.name === String(step))
      words.push(`「${field?.shape.title ?? String(step)}」`)
      at = field?.shape ?? null
    } else if (at?.kind === 'mapping') {
      words.push(`「${String(step)}」`)
      at = at.values
    } else {
      words.push(String(step))
      at = null
    }
  }
  while (at?.kind === 'optional') at = at.inner
  return { words, at }
}

/**
 * 把一条违规写成给人读的一句话；报错显示在它所属的参数旁边，所以不再说参数的名字，只说参数里面的那一节。
 * 给了参数的形状时，那一节用标题说（“第 2 项的「上游原文」至少 1 个字”）；没给时照路径（“order.ml 不能小于 10”）。
 * 关键字为空或在词汇之外时照原话。
 */
export function violationText(violation: Violation, shape?: Shape): string {
  const { keyword, params } = violation
  const place = shape === undefined ? null : placeOf(shape, violation.path.slice(1))
  const inner = place === null ? violation.path.slice(1).join('.') : place.words.join('的')
  const say = (text: string) => (inner === '' ? text : place === null ? `${inner} ${text}` : `${inner}${text}`)
  // 缺的那个字段也用它的标题说。
  const missing = (name: unknown) => {
    const at = place?.at
    if (at?.kind !== 'record') return String(name)
    return `「${at.fields.find((field) => field.name === name)?.shape.title ?? String(name)}」`
  }
  switch (keyword) {
    case 'minimum':
      return say(`不能小于 ${params.limit}`)
    case 'maximum':
      return say(`不能大于 ${params.limit}`)
    case 'exclusiveMinimum':
      return say(`要大于 ${params.limit}`)
    case 'exclusiveMaximum':
      return say(`要小于 ${params.limit}`)
    case 'minLength':
      return say(`至少 ${params.limit} 个字`)
    case 'maxLength':
      return say(`最多 ${params.limit} 个字`)
    case 'minItems':
      return say(`至少 ${params.limit} 项`)
    case 'maxItems':
      return say(`最多 ${params.limit} 项`)
    case 'multipleOf':
      return say(`要是 ${params.multipleOf} 的倍数`)
    case 'pattern':
      return say(`写法不对，要符合 ${params.pattern}`)
    case 'type':
      return say(`要是${TYPES[String(params.type)] ?? String(params.type)}`)
    case 'format':
      return say(`不是有效的${FORMATS[String(params.format)] ?? String(params.format)}`)
    case 'enum':
      return say('不在可选的取值里')
    case 'required':
      return violation.path.length === 0 ? '必须填写' : say(place === null ? `缺少 ${params.missingProperty}` : `缺少${missing(params.missingProperty)}`)
    case 'additionalProperties':
      return say(`没有 ${params.additionalProperty} 这一项`)
    default:
      return place === null || inner === '' ? violation.message : say(`：${violation.message}`)
  }
}
