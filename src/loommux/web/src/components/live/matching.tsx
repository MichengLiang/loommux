import type { CommandView, FieldView, Shape, ShapeKind } from '@hypermorph/view'
import { markOf } from '@hypermorph/view'
import { type ComponentType, createContext, type ReactNode, useContext } from 'react'
import { CodeInput } from './code-input'
import { ActionControl, ChoiceControl, type TriggerProps, FormControl, type Run } from './command-control'
import { LanguageValue } from './grammar'
import {
  ChoiceInput,
  CollectionInput,
  FileInputEntry,
  JsonInput,
  NumberInput,
  OptionalInput,
  RecordInput,
  TextInput,
  ToggleInput,
} from './parameter-input'
import {
  ChoiceValue,
  DateValue,
  DurationValue,
  FileValueEntry,
  isLong,
  LinkValue,
  ListValue,
  LogValue,
  MappingValue,
  NumberValue,
  OptionalValue,
  RangeValue,
  READ_BY_DEFAULT,
  RecordValue,
  TextValue,
  TimeValue,
  ToggleValue,
  UnclaimedMark,
  UnknownValue,
  UnionValue,
} from './shape-value'
import type { Live } from './use-live'

/*
 * 这个应用里“什么东西用什么件”：一张表，三个问题（docs/explanation/matching/table.rst）。
 *
 * 表里只有名字。键是 Python 一侧已经有的名字：类型的名字（type 别名与类名，大驼峰）、标记的名字（Mark 的类名）
 * 与无头层的形状词（小写）；前端不另造名字。应用写自己的 src/matching.tsx，展开 defaultMatching、覆盖几项，用
 * MatchingProvider 交下去；不放时用 defaultMatching。按成员名替换一处仍是 LiveObjectView 的 components。
 *
 * 画一个值时从最具体的名字找起，找到就用，一处只由找到的那一个件画，不叠加：类型的名字 → 值上的标记（照声明的
 * 顺序）→ 形状词。可空的外壳只按 optional 查：无头层把外壳上的名字与标记也合进了取值（view.rst），画取值的那一处
 * 会照它们查；外壳若也按名字查，应用给 Task 写的件就要自己处理 null。规则写在件里（成员是记录画表格之类），
 * 表一直很短。
 */

type JsonValue = FieldView['value']

/** 件收到的东西：值、值的完整形状、让它被选中的那个标记的字段（经类型名或形状词选中时没有），以及这一处是不是只有一行高。 */
export interface ValueProps<M = undefined> {
  value: unknown
  shape: Shape
  mark: M
  inline: boolean
}

/**
 * 填一个值的件：值与改它的回调，以及这个参数的校验结果（报错的那句话与输入框要带的 aria 属性）。described 里的
 * aria-labelledby 指向参数的标签：原生输入框由 <label for> 得到名字，不是原生输入框的件（contenteditable 的编辑区）照它得到。
 */
export interface InputProps<M = undefined> {
  id: string
  shape: Shape
  value: unknown
  onChange: (value: unknown) => void
  onBlur: () => void
  inputRef: (element: HTMLElement | null) => void
  required: boolean
  error: string | null
  described: { 'aria-invalid'?: true; 'aria-describedby'?: string; 'aria-labelledby': string }
  mark: M
}

/** 按一条命令的件：与 CommandControl 收到的相同，外加它备好的 run 与触发元素要带的无障碍属性（摊在按下的那个元素上）。 */
export interface ControlProps {
  command: CommandView
  live: Live
  field?: FieldView
  run: Run
  triggerProps: TriggerProps
}

// 表里的件常常只认一种形状（RangeValue 只收 range）或一个标记的字段（ValueProps<{ code: string }>），比表项的类型窄。
// 函数类型的参数在 strictFunctionTypes 下按逆变检查，这样的件放不进表；方法的参数按双变检查，React 自己的类型
// 也用过这个写法放宽组件的 props。
type Component<P> = { bivariance(props: P): ReactNode }['bivariance']
export type ValueComponent = Component<ValueProps<any>>
export type InputComponent = Component<InputProps<any>>
export type ControlComponent = ComponentType<ControlProps>

/**
 * 一张小表的键：不给 Name 时是任意字符串；给了（生成的句柄导出的 DeclaredName：领域里起过的类型名与标记名）
 * 就只能是这些名字与形状词，写错的键由 tsc 指出（docs/explanation/matching/view.rst 的“生成的句柄留着名字”）。
 * 每一项都可以不写：缺的那一项用默认的。
 */
type Keyed<Name extends string, C> = string extends Name ? Record<string, C> : Partial<Record<Name | ShapeKind, C>>

export interface Matching<Name extends string = string> {
  /** 这种值怎么看：键是类型的名字、标记的名字或形状词。 */
  values: Keyed<Name, ValueComponent>
  /** 这种值怎么填：键与 values 相同，参数的形状与字段的形状是同一种东西。 */
  inputs: Keyed<Name, InputComponent>
  /** 这种操作怎么按：action、choice、form（@hypermorph/view 的操作形状）。 */
  controls: Record<string, ControlComponent>
}

const defaultValues = {
  toggle: ToggleValue,
  choice: ChoiceValue,
  range: RangeValue,
  number: NumberValue,
  text: TextValue,
  log: LogValue,
  file: FileValueEntry,
  time: TimeValue,
  date: DateValue,
  duration: DurationValue,
  link: LinkValue,
  collection: ListValue,
  tuple: ListValue,
  mapping: MappingValue,
  record: RecordValue,
  optional: OptionalValue,
  union: UnionValue,
  unknown: UnknownValue,
} satisfies Record<ShapeKind, ValueComponent>

const defaultInputs = {
  toggle: ToggleInput,
  choice: ChoiceInput,
  range: NumberInput,
  number: NumberInput,
  text: TextInput,
  log: TextInput,
  file: FileInputEntry,
  time: TextInput,
  date: TextInput,
  duration: TextInput,
  link: TextInput,
  collection: CollectionInput,
  tuple: JsonInput,
  mapping: JsonInput,
  record: RecordInput,
  optional: OptionalInput,
  // 填的人先得说出是哪一支，表单画不出这一步；与说不出形状的值一样按 JSON 填，检查照 schema 说哪里不对。
  union: JsonInput,
  unknown: JsonInput,
} satisfies Record<ShapeKind, InputComponent>

/** 默认的表：每个形状词一项，随 SDK 发的标记里有自己画法的（文法）各一项，三种操作形状各一项。应用的表从它展开。 */
export const defaultMatching: Matching = {
  values: { ...defaultValues, Language: LanguageValue },
  inputs: { ...defaultInputs, Language: CodeInput },
  controls: { action: ActionControl, choice: ChoiceControl, form: FormControl },
}

const MatchingContext = createContext<Matching>(defaultMatching)

export function MatchingProvider({ value, children }: { value: Matching; children: ReactNode }) {
  return <MatchingContext value={value}>{children}</MatchingContext>
}

export function useMatching(): Matching {
  return useContext(MatchingContext)
}

/**
 * 照查找链在一张小表里找这个形状的件：类型的名字 → 标记（照声明顺序）→ 形状词。应用的表缺了某个形状词时用
 * 默认的那一项，所以链一定找得到。``key`` 是找到的那一项在表里的键。
 */
export function lookup<C>(
  table: Record<string, C>,
  fallback: Record<string, C>,
  shape: Shape,
): { component: C; mark: Record<string, JsonValue> | undefined; by: 'name' | 'mark' | 'kind'; key: string } {
  if (shape.kind !== 'optional') {
    if (shape.name !== undefined && Object.hasOwn(table, shape.name)) return { component: table[shape.name], mark: undefined, by: 'name', key: shape.name }
    for (const { mark } of shape.marks) {
      if (Object.hasOwn(table, mark)) return { component: table[mark], mark: markOf(shape, mark), by: 'mark', key: mark }
    }
  }
  return { component: Object.hasOwn(table, shape.kind) ? table[shape.kind] : fallback[shape.kind], mark: undefined, by: 'kind', key: shape.kind }
}

/** 一处值由 values 里哪几项画：查找链找到的键；可空的外壳由 optional 画，取值再经 <Value> 查，接着说它的。 */
export function drawnBy(shape: Shape, values: Record<string, ValueComponent>): string[] {
  const { key } = lookup(values, defaultMatching.values, shape)
  return shape.kind === 'optional' ? [key, ...drawnBy(shape.inner, values)] : [key]
}

/**
 * 画一个值的唯一入口；默认的件画嵌套的值（记录的字段、集合的成员、可空的取值）也经这里，点名一次处处生效。
 *
 * 按形状词画的时候，值上还有表里没人认领、默认的件也不读的标记，就照实写在值后面（defaults.rst 的“没人认领的
 * 名字照实显示”）。经名字或标记选中的件读得到整个形状，标记由它处理；可空的外壳不写，它的标记合在取值上，由
 * 画取值的那一处写。
 */
export function Value({ shape, value, inline = false }: { shape: Shape; value: unknown; inline?: boolean }) {
  const { values } = useMatching()
  const { component: Found, mark, by } = lookup(values, defaultMatching.values, shape)
  const found = <Found value={value} shape={shape} mark={mark} inline={inline} />
  const unclaimed =
    by === 'kind' && shape.kind !== 'optional' ? shape.marks.filter(({ mark }) => !READ_BY_DEFAULT.has(mark) && !Object.hasOwn(values, mark)) : []
  if (unclaimed.length === 0) return found
  // 同一个标记可以写几次（Tag("a"), Tag("b")），位置才是它们的键。
  const marks = unclaimed.map((item, index) => <UnclaimedMark key={index} mark={item} />)
  return isLong(shape) && !inline ? (
    <div className="flex flex-col items-start gap-1">
      {found}
      <span className="flex flex-wrap gap-1">{marks}</span>
    </div>
  ) : (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {found}
      {marks}
    </span>
  )
}

/** 填一个值的唯一入口；查找链与 Value 相同，查的是 inputs。 */
export function Input(props: Omit<InputProps, 'mark'>) {
  const { component: Found, mark } = lookup(useMatching().inputs, defaultMatching.inputs, props.shape)
  return <Found {...props} mark={mark} />
}

/** 按一条命令的控件；按命令名替换一处在它之前（LiveObjectView 的 components），这里按操作形状查。 */
export function Control(props: ControlProps) {
  const { controls } = useMatching()
  const Found = Object.hasOwn(controls, props.command.kind) ? controls[props.command.kind] : defaultMatching.controls[props.command.kind]
  return <Found {...props} />
}

