import type { Content } from '@hypermorph/state'
import { branchOf, markOf, type Shape } from '@hypermorph/view'
import { Check, X } from 'lucide-react'
import { type ReactNode, useLayoutEffect, useState } from 'react'
import { useStickToBottom } from 'use-stick-to-bottom'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { FileValue } from './file-field'
import { defaultMatching, lookup, useMatching, Value, type ValueProps } from './matching'
import { useCaller } from './watching'

/*
 * 默认的看：每个形状词一个件，登记在 defaultMatching.values（matching.tsx）。品味是三句话
 * （docs/explanation/matching/defaults.rst）：已知的画好，不知道的不猜，没人认领的照实显示。
 *
 * “已知”只指声明处说了的：结构、约束、标记、给人读的话。没有标题就是标识符，没有单位就是一个光秃秃的数，
 * 字段名里有 time、url 也不算数——猜对了会盖住“这里其实没人说过”，猜错了没有人知道去哪里纠正。
 * 嵌套的值（记录的字段、集合的成员、映射的值、可空的取值）一律经 <Value> 画，表里点了名的类型出现在哪一层
 * 都由同一个件画。
 *
 * 值宁可折行，也不越出卡片：一长串没有断点的文字（身份、哈希）的 min-content 就是整串的宽度，
 * 会把所在的列撑出去，而卡片是 overflow-hidden，越出去的部分被悄悄切掉，没有人发觉。所以文字值
 * 用 wrap-anywhere（overflow-wrap: anywhere 让 min-content 也能在任意处折；break-words 只管实际
 * 排版，不改 min-content，列照样被撑开），记录与映射的值列用 minmax(0,1fr)，让列可以窄过内容。
 */

type Of<K extends Shape['kind']> = ValueProps & { shape: Shape & { kind: K } }

/** 默认的件自己读的标记：它们由这里画进值里，不算“没人认领”。 */
export const READ_BY_DEFAULT: ReadonlySet<string> = new Set(['Unit', 'ValueTitles', 'ValueDescriptions'])

// 单位与数之间用窄的不换行空格：读起来是一个量，折行时不分开。
const UNIT_GAP = ' '

/**
 * 长值：一行放不下、名字在上值占满整行的那几种（defaults.rst 的“行有两种”）。长短由形状就知道；可空的值按取值判。
 * 在一行高的地方（单元格、回执）长值排成一行，由那一处的窗（Peek）裁成一行，点开看全。
 */
export function isLong(shape: Shape): boolean {
  switch (shape.kind) {
    case 'optional':
      return isLong(shape.inner)
    case 'union':
      return shape.options.some(isLong)
    case 'text':
      return shape.format === 'multiline' || markOf(shape, 'Language') !== undefined
    case 'log':
    case 'collection':
    case 'tuple':
    case 'mapping':
    case 'record':
    case 'unknown':
      return true
    default:
      return false
  }
}

/** 悬停时浮出的一句话（原值、精确的时刻、取值的解释）。说明同时写进读屏文字，悬停不到的人也读得到。 */
function Hint({ text, children }: { text: string; children: ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger render={<span className="wrap-anywhere" />}>
        {children}
        <span className="sr-only">（{text}）</span>
      </TooltipTrigger>
      {/* 浮层用 text-sm：shadcn 默认的 text-xs 是 12px，低于中文句子 14px 的下限。 */}
      <TooltipContent className="text-sm">{text}</TooltipContent>
    </Tooltip>
  )
}

/**
 * 真与假是一个事实，不是一个开关（能拨的是它的设值器），所以画成两种记号，不写“开/关”：表格里写事实的老惯例
 * ✓ 与 ✕。假不用短横——短横是“没有值”的记号，两者要一眼分得开。
 */
export function ToggleValue({ value }: ValueProps) {
  const Mark = value ? Check : X
  return (
    <span role="img" aria-label={value ? '真' : '假'} data-value={String(Boolean(value))} className="inline-flex align-middle">
      <Mark aria-hidden="true" className={value ? 'size-4' : 'size-4 text-muted-foreground'} />
    </span>
  )
}

/**
 * 一个取值在声明处的话：它的键、标题（ValueTitles）与解释（ValueDescriptions）。看、填与设值器都照它写选项，
 * 取值本身仍是程序与模型照着说话的那个词。键按 JSON 对象的键写：Literal[1, 2] 的键是 "1"、"2"（与 Python 一侧
 * fields.py 的检查同一条规矩）。
 */
export function choiceWords(shape: Shape, value: unknown): { key: string; title: string | undefined; explanation: string | undefined } {
  const key = typeof value === 'string' ? value : JSON.stringify(value)
  const title = (markOf(shape, 'ValueTitles')?.values as Record<string, string> | undefined)?.[key]
  const explanation = (markOf(shape, 'ValueDescriptions')?.values as Record<string, string> | undefined)?.[key]
  return { key, title, explanation }
}

/** 有限取值：取值有标题时写标题，原来的取值在悬停处；有解释时，短值行放进悬停处，整行的地方写在旁边。 */
export function ChoiceValue({ shape, value, inline }: ValueProps) {
  const { key, title, explanation } = choiceWords(shape, value)
  const shown = title ?? String(value)
  const hint = [title === undefined ? null : key, inline ? explanation : null].filter(Boolean).join('：')
  return (
    <span className="wrap-anywhere">
      {hint ? <Hint text={hint}>{shown}</Hint> : shown}
      {!inline && explanation !== undefined && <span className="ml-2 text-muted-foreground">{explanation}</span>}
    </span>
  )
}

function Quantity({ shape, value }: { shape: Shape; value: unknown }) {
  const unit = markOf(shape, 'Unit')?.unit
  return (
    <span className="tabular-nums wrap-anywhere">
      {String(value)}
      {typeof unit === 'string' && UNIT_GAP + unit}
    </span>
  )
}

export function NumberValue({ shape, value }: ValueProps) {
  return <Quantity shape={shape} value={value} />
}

/** 两端有界的数：数与单位在前，再画出它在区间里的位置。位置条宽度固定，只是位置的示意，不是进度。 */
export function RangeValue({ shape, value }: Of<'range'>) {
  const low = shape.minimum ?? shape.exclusiveMinimum ?? 0
  const high = shape.maximum ?? shape.exclusiveMaximum ?? 100
  const percent = Math.min(100, Math.max(0, ((Number(value) - low) / (high - low)) * 100))
  return (
    <span className="inline-flex items-center gap-2">
      <Quantity shape={shape} value={value} />
      <span aria-hidden="true" className="relative h-1.5 w-16 shrink-0 overflow-clip rounded-full bg-muted">
        <span className="absolute inset-y-0 left-0 rounded-full bg-foreground/60" style={{ width: `${percent}%` }} />
      </span>
    </span>
  )
}

export function TextValue({ shape, value, inline }: Of<'text'>) {
  // 多行的文字（含标了文法的）保留它自己的换行；整行的地方照壳的行宽，不让一行长过阅读的舒适区。
  // 没声明多行的文字里也可能有换行与行首的空格（一条记事、一段带缩进的结果）：换行与空格都照实留着。
  // pre-line 只留换行、会把连续的空格并成一个，缩进就没了，所以用 pre-wrap。
  // 一行高的地方的长文字不折行地排出来，裁与量是窗的事：件自己裁了，窗就量不出藏着多少（table.rst 的“件收到什么”）。
  // 一行最宽取壳的 --app-measure，没有壳时 33em（grammar.tsx 同一条）。
  return isLong(shape) ? (
    <span className={inline ? 'whitespace-pre' : 'block max-w-[var(--app-measure,33em)] whitespace-pre-wrap wrap-anywhere'}>{String(value)}</span>
  ) : (
    <span className="whitespace-pre-wrap wrap-anywhere">{String(value)}</span>
  )
}

/**
 * 日期与时间照页面声明的语言写（<html lang>）：Intl 收到 undefined 时跟的是运行环境，中文页面在英文环境的浏览器里
 * 会写成 “Nov 14, 2026”。页面没声明语言、或是没有页面的服务端渲染，才交给运行环境。
 */
function pageLocale(): string | undefined {
  return (typeof document === 'undefined' ? '' : document.documentElement.lang) || undefined
}

/**
 * 时刻照读者的时区与语言写出，写到秒，精确的原文在悬停处。字符串解析不出时照原文。
 *
 * 秒是值的一部分：只写到分钟，同一分钟里的几件事分不出先后，几秒一刷的读数看不出旧了多久（defaults.rst 的
 * “时刻、日子、时长”）。timeStyle 'medium' 是各语言自己带秒的写法，与 dateStyle 'medium' 同一档。
 */
export function TimeValue({ value }: ValueProps) {
  const raw = String(value)
  const moment = new Date(raw)
  if (Number.isNaN(moment.getTime())) return <span className="tabular-nums wrap-anywhere">{raw}</span>
  const shown = new Intl.DateTimeFormat(pageLocale(), { dateStyle: 'medium', timeStyle: 'medium' }).format(moment)
  return (
    <Hint text={raw}>
      <time dateTime={raw} className="tabular-nums">{shown}</time>
    </Hint>
  )
}

/** 日子没有时刻也没有时区：按 UTC 读、按 UTC 写，否则西边的读者会看到前一天。 */
export function DateValue({ value }: ValueProps) {
  const raw = String(value)
  const day = new Date(`${raw}T00:00:00Z`)
  if (Number.isNaN(day.getTime())) return <span className="tabular-nums wrap-anywhere">{raw}</span>
  const shown = new Intl.DateTimeFormat(pageLocale(), { dateStyle: 'medium', timeZone: 'UTC' }).format(day)
  return (
    <Hint text={raw}>
      <time dateTime={raw} className="tabular-nums">{shown}</time>
    </Hint>
  )
}

const DURATION = /^(-)?P(?:(\d+(?:\.\d+)?)Y)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)W)?(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$/
const DURATION_UNITS = ['years', 'months', 'weeks', 'days', 'hours', 'minutes', 'seconds'] as const

/** ISO 8601 的时长（pydantic 写 PT1H5M3S、P1DT2H）解析成各个单位；解析不出时为 null。 */
export function parseDuration(raw: string): Partial<Record<(typeof DURATION_UNITS)[number], number>> | null {
  const match = DURATION.exec(raw)
  if (match === null || match.slice(2).every((part) => part === undefined)) return null
  const sign = match[1] ? -1 : 1
  const parts: Partial<Record<(typeof DURATION_UNITS)[number], number>> = {}
  DURATION_UNITS.forEach((unit, index) => {
    const part = match[index + 2]
    if (part !== undefined && Number(part) !== 0) parts[unit] = sign * Number(part)
  })
  return parts
}

type DurationFormatter = { format(duration: Record<string, number>): string }
type DurationFormatConstructor = new (locale?: string, options?: { style: string }) => DurationFormatter

/** 时长照读者的语言写出（Intl.DurationFormat），原文在悬停处。 */
export function DurationValue({ value }: ValueProps) {
  const raw = String(value)
  const parts = parseDuration(raw)
  const Format = (Intl as unknown as { DurationFormat?: DurationFormatConstructor }).DurationFormat
  if (parts === null || Format === undefined) return <span className="tabular-nums wrap-anywhere">{raw}</span>
  // 零时长没有任何非零的单位，DurationFormat 收空对象会报错，写成 0 秒。
  const shown = new Format(pageLocale(), { style: 'short' }).format(Object.keys(parts).length === 0 ? { seconds: 0 } : parts)
  return (
    <Hint text={raw}>
      <span className="tabular-nums">{shown}</span>
    </Hint>
  )
}

// 只有这几种协议画成可点的链接：URL 类型也收 javascript: 这样的地址，点开就是执行。
const OPENABLE = new Set(['http:', 'https:', 'mailto:'])

/**
 * 地址：可以打开的画成链接，在新标签页打开；其余照原文。
 *
 * 相对的地址（format uri-reference）以页面的地址为基准解析，与浏览器解析 href 用的是同一个基准，所以 href 写原文：一个服务在
 * 自己的对象里写下相对自己的路，它自己的检查器就挂在那个地址下，照页面解析正好落到那里。解析出来的协议照样只放行上面几种。
 * 没有页面（服务端渲染、Node 里的测试）时没有基准，相对的地址照原文。链接总在新标签页打开：它指向的是正在看的对象以外的地方，
 * 这一页留着。
 *
 * 与这一页同源的链接带上这一页的署名（docs/explanation/matching/spec.rst）：署名像 Cookie，跟着同一个源走；不带过去，同源的另一页
 * 就成了“未署名”，要署名的按钮按不了。地址里已经写了 caller 的照它写的；别的源不带，署名不外传给别人的服务。空字符串是一个署名，
 * 只有 null（这一页没有署名）不带。带署名时 href 写解析后的地址：在相对的地址上补查询串要先知道它落在哪（它可能自带查询串或
 * 片段），解析后的地址正是浏览器照原文会去的那一个。
 *
 * 给人读的字是 decodeURI 解码过的原文：中文名不再是一长串百分号；保留字符（%2F 这样的斜线）不解码，名字仍看得出是一段。
 */
export function LinkValue({ value }: ValueProps) {
  const raw = String(value)
  const href = linkHref(raw, typeof document === 'undefined' ? undefined : document.baseURI, useCaller())
  const shown = readable(raw)
  return href === null ? (
    <span className="wrap-anywhere">{shown}</span>
  ) : (
    <a href={href} target="_blank" rel="noreferrer" className="underline underline-offset-4 wrap-anywhere">
      {shown}
    </a>
  )
}

/** 一个地址画成链接时的 href；不能打开（解析不了、协议不放行）时为 null。``page`` 是页面的地址，没有页面时不给。 */
export function linkHref(raw: string, page: string | undefined, caller: string | null): string | null {
  let target: URL
  try {
    target = new URL(raw, page)
  } catch {
    return null
  }
  if (!OPENABLE.has(target.protocol)) return null
  const signed = page !== undefined && caller !== null && target.origin === new URL(page).origin && !target.searchParams.has('caller')
  return signed ? withCaller(target, caller) : raw
}

/** 在解析后的地址上补上署名：照原样留着已有的查询串（不经 URLSearchParams 重写），只在末尾接一项。 */
function withCaller(target: URL, caller: string): string {
  const url = new URL(target)
  const pair = `caller=${encodeURIComponent(caller)}`
  url.search = url.search ? `${url.search}&${pair}` : `?${pair}`
  return url.href
}

function readable(raw: string): string {
  try {
    return decodeURI(raw)
  } catch {
    return raw
  }
}

export function LogValue({ shape, value, inline }: ValueProps) {
  const text = String(value)
  if (inline) return <span className="whitespace-pre">{text}</span>
  return (
    <Following label={shape.title ?? '追加的文字'}>
      <pre className="font-sans text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {text || <span className="text-muted-foreground">还没有记录</span>}
      </pre>
    </Following>
  )
}

export function FileValueEntry({ value }: ValueProps) {
  return <FileValue value={value as Content} />
}

/**
 * 成员是一条没人点名的记录时，它们才合成一张表格：应用在表里给它的类型（或标记）配了件，点名一次就该处处由那个件画
 * （table.rst 的“嵌套处处生效”），表格不能把它拆成一格一格。
 */
function useTabular(shape: Shape): (Shape & { kind: 'record' }) | null {
  const { values } = useMatching()
  if (shape.kind !== 'record') return null
  return lookup(values, defaultMatching.values, shape).by === 'kind' ? shape : null
}

const fieldLabel = (field: { name: string; shape: Shape }) => field.shape.title ?? field.name

/**
 * 一列的单元格怎样排，看这一列的值是什么：
 * - 文字在 8em 到 20em 之间折行：中文的最小内容宽度只有一个字，不给下限，表格会把文字列压成一字一行去塞满区域；
 * - 长值是一行摘要，给它固定的 12rem：它不再吃下表格剩下的全部宽度，别的列按内容分；
 * - 数、取值、时刻、开关这类短记号照 shadcn 的默认不折行。
 * 各列的下限加起来放不下时，表格在自己的滚动区里横向滚动（TableScroll）。
 */
function cellClass(shape: Shape): string | undefined {
  if (isLong(shape)) return 'w-48 max-w-48 min-w-48'
  const core = shape.kind === 'optional' ? shape.inner : shape
  return core.kind === 'text' ? 'max-w-[20em] min-w-[8em] whitespace-normal' : undefined
}

/**
 * 表格放不下时在自己这里横向滚动，页面与面板不跟着变宽（defaults.rst 的“做工的底线”：只在设计过的地方滚动）。
 * 真放不下时它才是一块可聚焦、有名字的滚动区：里面常常没有可聚焦的东西，键盘用户不聚焦它就滚不动（axe 的
 * scrollable-region-focusable）；放得下时不多出一个 Tab 停顿、也不多出一个地标。
 *
 * 滚动的是这一层：shadcn 的 Table 自带一层 overflow-x-auto 的容器，可应用的原子不归 registry 改，那一层在这里
 * 改成照常溢出，宽出来的部分交给这块声明过的区域。
 */
function TableScroll({ label, children }: { label: string; children: ReactNode }) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const [overflowing, setOverflowing] = useState(false)
  useLayoutEffect(() => {
    if (box === null) return
    const measure = () => setOverflowing(box.scrollWidth > box.clientWidth)
    measure()
    // 区域随面板变宽变窄，表格随行与值变宽变窄：两头都要重量。
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    const table = box.querySelector('table')
    if (table !== null) observer.observe(table)
    return () => observer.disconnect()
  }, [box])
  return (
    <div
      ref={setBox}
      data-scroll-region
      {...(overflowing ? { tabIndex: 0, role: 'region', 'aria-label': label } : {})}
      className="w-full overflow-x-auto rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&>[data-slot=table-container]]:overflow-visible"
    >
      {children}
    </div>
  )
}

/** 记录的集合与映射画成表格：一条记录一行，一个字段一列，映射多一列键；表头是字段的标题，键那一列是键的标题，没说时写“键”。 */
function RecordTable({ label, keys, record, rows }: { label: string; keys?: Shape; record: Shape & { kind: 'record' }; rows: [string | null, unknown][] }) {
  const keyed = rows.some(([key]) => key !== null)
  return (
    <TableScroll label={label}>
      <Table>
        <TableHeader>
          <TableRow>
            {keyed && <TableHead className="text-muted-foreground">{keys?.title ?? '键'}</TableHead>}
            {record.fields.map((field) => (
              <TableHead key={field.name}>{fieldLabel(field)}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(([key, row], index) => (
            // 集合的成员没有身份，位置就是它们的键；映射有自己的键。
            <TableRow key={key ?? index}>
              {keyed && <TableCell className="tabular-nums text-muted-foreground">{key}</TableCell>}
              {record.fields.map((field) => (
                <TableCell key={field.name} className={cellClass(field.shape)}>
                  <Cell shape={field.shape} value={(row as Record<string, unknown> | null)?.[field.name]} />
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableScroll>
  )
}

/**
 * 一扇窗的行数上界（defaults.rst 的“一行高的地方是一扇窗”）。短值三行：两三行的记事与结果照实读得到，一行记录至多
 * 三行高；长值一行，它本来就是摘要。三是品味常数，不出自哪条规格。
 */
const CELL_LINES = 3
const LONG_LINES = 1
const WINDOW = { [LONG_LINES]: 'block max-h-[1lh] truncate', [CELL_LINES]: 'line-clamp-3 max-h-[3lh]' } as const

// 窗里只排值的头部：窗只有几行高，把一段一直追加的长值整个排一遍版再让 CSS 裁掉，代价随值的长度增长。两千字远多于
// 三行放得下的字，被切过也算放不下。
const HEAD = 2000

// 这几种形状在一行高的地方写“N 项”：窗里不是全部，量不出来，总是点得开。
const COUNTED: ReadonlySet<Shape['kind']> = new Set(['collection', 'tuple', 'mapping', 'record'])

/** 空的值照实空着（空的文字、没有值、空的集合与映射）：没有可以点开看的东西。 */
function isEmpty(value: unknown): boolean {
  if (value === null || value === '') return true
  if (Array.isArray(value)) return value.length === 0
  return typeof value === 'object' && Object.keys(value).length === 0
}

/** 单元格是一扇窗：短值至多三行，长值一行，放不下时点开看全。 */
function Cell({ shape, value }: { shape: Shape; value: unknown }) {
  if (value === undefined) return null
  if (isEmpty(value)) return <Value shape={shape} value={value} inline />
  return <Peek shape={shape} value={value} lines={isLong(shape) ? LONG_LINES : CELL_LINES} />
}

/**
 * 一扇有行数上界的窗（单元格、回执）：值经表里的件、带着 inline 画进窗里，窗裁到 lines 行。放得下，窗就是值本身；
 * 放不下，窗是一个按钮，点开在浮层里用平常的画法看全。上界在窗里、不在件里：同一个件也画面板的短值行，那里没有
 * 浮层，件自己裁就是悄悄裁掉内容；上界与“看全”是一对，只有握着浮层的这一处有资格裁。
 *
 * 放不放得下由窗里实际排出来的东西量（高与宽都量；窗随单元格变宽变窄，所以跟着 ResizeObserver 重量），不由值的
 * 字符串猜：末尾带一个换行的单行文字排出来仍是一行。
 */
export function Peek({ shape, value, lines }: { shape: Shape; value: unknown; lines: typeof LONG_LINES | typeof CELL_LINES }) {
  // 元素存进状态：量出放不下以后窗改包进按钮，内层的 span 重新挂载；测量要跟着新元素重做，盯着旧元素的观察者在
  // 清理时断开（不然它在旧元素脱离文档、尺寸归零时把“放不下”量回“放得下”）。
  const [box, setBox] = useState<HTMLSpanElement | null>(null)
  const [clipped, setClipped] = useState(false)
  const core = shape.kind === 'optional' ? shape.inner : shape
  const head = typeof value === 'string' && value.length > HEAD ? value.slice(0, HEAD) : value
  useLayoutEffect(() => {
    if (box === null) return
    // 多一个像素的余量：行高与字体度量的小数部分会让刚好放得下的内容量出零点几个像素的溢出。
    const measure = () => setClipped(box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    return () => observer.disconnect()
  }, [box, value])
  const view = (
    <span ref={setBox} className={WINDOW[lines]}>
      <Value shape={shape} value={head} inline />
    </span>
  )
  if (!clipped && head === value && !COUNTED.has(core.kind)) return view
  return (
    <Popover>
      <PopoverTrigger
        render={
          <button
            type="button"
            // 一行的窗照旧用点状下划线示意点得开；三行的窗处处画下划线太吵，悬停时托一层底色。
            className={
              lines === LONG_LINES
                ? 'block max-w-full text-left underline decoration-dotted underline-offset-4'
                : 'block max-w-full cursor-pointer rounded-sm text-left hover:bg-muted'
            }
          />
        }
      >
        {view}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto max-w-[min(40rem,90vw)]">
        {/*
          浮层不越出视口：高度不过定位器量出的可用高度（Base UI 的 --available-height），超出在自己里面滚。它是一块声明过的
          滚动区：可以聚焦、有名字，打开时焦点落在它上面，键盘就滚得动（defaults.rst 的“做工的底线”）。
        */}
        <div
          tabIndex={0}
          role="region"
          data-scroll-region
          aria-label={shape.title ?? '完整的值'}
          className="max-h-[min(var(--available-height),32rem)] overflow-y-auto rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <Value shape={shape} value={value} />
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** 一行高的地方，集合、映射与记录说自己有几项；空的写“无”。 */
function Counted({ count }: { count: number }) {
  return count === 0 ? <span className="text-muted-foreground">无</span> : <span>{count} 项</span>
}

function Chip({ children }: { children: ReactNode }) {
  return <span className="inline-flex max-w-full items-center rounded-md bg-muted px-1.5 text-sm">{children}</span>
}

/** 集合与元组：成员是没人点名的记录时是表格；点了名的成员一个一个交给那个件；其余画成小块，空的写“无”。 */
export function ListValue({ shape, value, inline }: Of<'collection' | 'tuple'>) {
  const items = value as unknown[]
  const member = shape.kind === 'collection' ? shape.items : null
  const record = useTabular(member ?? shape)
  if (inline) return <Counted count={items.length} />
  if (items.length === 0) return <span className="text-muted-foreground">无</span>
  if (member !== null && record !== null) return <RecordTable label={shape.title ?? '表格'} record={record} rows={items.map((item) => [null, item])} />
  if (member !== null && isLong(member)) {
    return (
      <div className="flex flex-col gap-2">
        {items.map((item, index) => (
          <Value key={index} shape={member} value={item} />
        ))}
      </div>
    )
  }
  return (
    <span className="flex flex-wrap gap-1">
      {items.map((item, index) => (
        // 集合成员没有身份，位置就是它们的键。
        <Chip key={index}>
          <Value shape={shape.kind === 'tuple' ? shape.items[index] : shape.items} value={item} inline />
        </Chip>
      ))}
    </span>
  )
}

export function MappingValue({ shape, value, inline }: Of<'mapping'>) {
  const entries = Object.entries(value as Record<string, unknown>)
  const record = useTabular(shape.values)
  if (inline) return <Counted count={entries.length} />
  if (entries.length === 0) return <span className="text-muted-foreground">无</span>
  if (record !== null) return <RecordTable label={shape.title ?? '表格'} keys={shape.keys} record={record} rows={entries} />
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
      {entries.map(([key, item]) => (
        <Entry key={key} label={key}>
          <Value shape={shape.values} value={item} inline={!isLong(shape.values)} />
        </Entry>
      ))}
    </dl>
  )
}

/** 一条记录：字段一行一项，名字是字段的标题，没有标题就是字段名。 */
export function RecordValue({ shape, value, inline }: Of<'record'>) {
  if (inline) return <Counted count={shape.fields.length} />
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
      {shape.fields.map((field) => (
        <Entry key={field.name} label={fieldLabel(field)}>
          <Value shape={field.shape} value={(value as Record<string, unknown>)[field.name]} inline={!isLong(field.shape)} />
        </Entry>
      ))}
    </dl>
  )
}

/** 没有值时是一个不抢眼的记号；有值时由取值那一处照它的名字与标记查件。 */
export function OptionalValue({ shape, value, inline }: Of<'optional'>) {
  if (value !== null) return <Value shape={shape.inner} value={value} inline={inline} />
  return (
    <span className="text-muted-foreground">
      <span aria-hidden="true">—</span>
      <span className="sr-only">没有值</span>
    </span>
  )
}

export function UnknownValue({ value }: ValueProps) {
  return <code className="text-sm wrap-anywhere">{JSON.stringify(value)}</code>
}

/**
 * 并集的一个值照它所属的那一支画（branchOf）：那一支再经 <Value> 查，名字、标记与形状词都按它。值说不清自己是哪一支时，
 * branchOf 交回 unknown，照原样写 JSON，不替它挑。
 */
export function UnionValue({ shape, value, inline }: Of<'union'>) {
  return <Value shape={branchOf(shape, value)} value={value} inline={inline} />
}

/**
 * 一个名字到了而表里没有它的件：值照结构画，后面跟一个小块写着标记带的话（Currency("CNY") 是“CNY”），悬停写出
 * 名字与字段。写的人同时看到两件事：那句声明到了；缺的是表里的哪一行（defaults.rst 的“没人认领的名字照实显示”）。
 */
export function UnclaimedMark({ mark }: { mark: Record<string, unknown> & { mark: string } }) {
  const { mark: name, ...fields } = mark
  const words = Object.values(fields).map((item) => (typeof item === 'string' ? item : JSON.stringify(item)))
  const spelled = `${name}(${Object.entries(fields).map(([key, item]) => `${key}=${JSON.stringify(item)}`).join(', ')})`
  return (
    <Chip>
      <Hint text={spelled}>
        <span data-mark={name} className="text-muted-foreground">{words.join(' ') || name}</span>
      </Hint>
    </Chip>
  )
}

function Entry({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  )
}

/**
 * 追加的文字是一块声明过的滚动区（defaults.rst 的“做工的底线”）：读者停在底部时跟着新内容走；往上翻着读的时候
 * 留在原处，新说的话不把人拽回底部。跟不跟由 use-stick-to-bottom 判断——它看的是读者自己滚到了哪里，内容变高时
 * 只在原本贴底时才贴回去，这正是聊天类界面的成熟做法，不手写一份。
 *
 * 区域可以拿到键盘焦点（tabIndex 0）：里面常常没有可聚焦的东西，不聚焦它，键盘用户就滚不动（axe 的
 * scrollable-region-focusable）。名字取这个值的标题。data-scroll-region 声明这是设计过的滚动区，版面检查据此放行它。
 */
export function Following({ label, children }: { label: string; children: ReactNode }) {
  // 贴回底部不做动画：跟随是在赶上内容，不是在解释一次位移；减弱动效的设置下也一样。
  const { scrollRef, contentRef } = useStickToBottom({ initial: 'instant', resize: 'instant' })
  return (
    <div
      ref={scrollRef}
      tabIndex={0}
      role="region"
      data-scroll-region
      aria-label={label}
      className="max-h-96 w-full overflow-y-auto rounded-md bg-muted outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <div ref={contentRef} className="p-3">
        {children}
      </div>
    </div>
  )
}
