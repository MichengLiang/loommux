import { type CSSProperties, Fragment, memo, useMemo, useState } from 'react'

/*
 * 终端输出（标了 Language("ansi") 的文字）：颜色由程序自己用 ANSI 转义写（ECMA-48 的 SGR，CSI … m）。这里把一段带转义的
 * 文字拆成行，每行是一串“文字加它当时的样式”，照程序自己的颜色画（docs/explanation/matching/defaults.rst 的“终端输出”）。
 * 其余的转义（光标、清行、窗口标题、超链接）与控制字符一律丢掉，不让它们以字面出现。
 *
 * 为什么自己拆，不交给 streamdown 的高亮、shiki 的 ansi 或现成的解析库：defaults.rst 的“终端输出”里写着各自漏在哪
 * （shiki 把 ESC [ 2 K 一直读到下一个 m，吞掉中间的字；anser、ansi_up 留下 OSC 标题的字面、不认冒号写法；它们都不管
 * 没到齐的转义与回车）。文法取自 ECMA-48 的 5.4（CSI 的参数字节 0x30–0x3F、中间字节 0x20–0x2F、结束字节 0x40–0x7E）
 * 与 8.3.89（OSC 以 BEL 或 ST 结束）。
 */

/** 0–15 是调色板里的号（前八个是 30–37，后八个是亮色 90–97）；其余是程序自己给的 rgb。 */
export type Color = number | readonly [number, number, number]

export interface Style {
  fg?: Color
  bg?: Color
  bold?: true
  dim?: true
  italic?: true
  underline?: true
  strike?: true
  inverse?: true
}

export interface Run {
  text: string
  style: Style
}

export type Line = Run[]

// 一个记号是下面之一，依次：完整的 CSI；完整的 OSC 与同属字符串类的 DCS、SOS、PM、APC（以 BEL 或 ST 结束）；ESC 加中间
// 字节再加结束字节（选字符集一类；结束字节的范围不含 [ ] P X ^ _，它们开的是 CSI 与字符串类）；回车加换行；单独的回车；
// 末尾没到齐的转义（流还在追加，到齐了下一次再拆，所以单独成一组）；其余的控制字符（制表符与换行除外）。
const TOKEN =
  /(\x1b\[[0-?]*[ -/]*[@-~])|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[ -/]*[0-OQ-WYZ\\`-~]|(\r?\n)|(\r)|(\x1b(?:\[[0-?]*[ -/]*|[\]PX^_][^\x07\x1b]*\x1b?|[ -/]*)$)|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g
const SGR = /^\x1b\[([0-9;:]*)m$/

/** 256 色表里 16 号以后的两段：6×6×6 的色立方与 24 级灰（xterm 的取值）。 */
function indexed(n: number): Color | undefined {
  if (n < 0 || n > 255) return undefined
  if (n < 16) return n
  if (n < 232) {
    const level = (k: number) => (k === 0 ? 0 : 55 + k * 40)
    const m = n - 16
    return [level(Math.floor(m / 36)), level(Math.floor(m / 6) % 6), level(m % 6)]
  }
  const gray = 8 + (n - 232) * 10
  return [gray, gray, gray]
}

/** 一条 SGR 的参数改一份样式。未认得的参数忽略；38 与 48 吃掉后面跟着的几个参数（分号写法）或自带子参数（冒号写法）。 */
function applySgr(style: Style, body: string): Style {
  const next: Style = { ...style }
  const params = body === '' ? ['0'] : body.split(';')
  for (let i = 0; i < params.length; i++) {
    const [head, ...sub] = params[i].split(':')
    const code = head === '' ? 0 : Number(head)
    if (code === 38 || code === 48) {
      // 冒号写法 38:2::r:g:b 与 38:2:r:g:b、38:5:n；分号写法 38;2;r;g;b 与 38;5;n。
      const spec = sub.length > 0 ? sub : params.slice(i + 1, i + 5)
      const mode = spec[0]
      const take = mode === '2' ? 3 : mode === '5' ? 1 : 0
      const numbers = (sub.length > 0 ? spec.slice(-take) : spec.slice(1, 1 + take)).map(Number)
      if (sub.length === 0) i += 1 + take
      const color =
        mode === '5' ? indexed(numbers[0]) : mode === '2' && numbers.length === 3 && numbers.every((n) => n >= 0 && n <= 255) ? (numbers as [number, number, number]) : undefined
      if (color !== undefined) next[code === 38 ? 'fg' : 'bg'] = color
      continue
    }
    if (code === 0) for (const key of Object.keys(next)) delete next[key as keyof Style]
    else if (code === 1) next.bold = true
    else if (code === 2) next.dim = true
    else if (code === 3) next.italic = true
    else if (code === 4) {
      if (sub[0] === '0') delete next.underline
      else next.underline = true
    } else if (code === 7) next.inverse = true
    else if (code === 9) next.strike = true
    else if (code === 21) next.underline = true
    else if (code === 22) {
      delete next.bold
      delete next.dim
    } else if (code === 23) delete next.italic
    else if (code === 24) delete next.underline
    else if (code === 27) delete next.inverse
    else if (code === 29) delete next.strike
    else if (code >= 30 && code <= 37) next.fg = code - 30
    else if (code === 39) delete next.fg
    else if (code >= 40 && code <= 47) next.bg = code - 40
    else if (code === 49) delete next.bg
    else if (code >= 90 && code <= 97) next.fg = code - 90 + 8
    else if (code >= 100 && code <= 107) next.bg = code - 100 + 8
  }
  return next
}

const sameColor = (a?: Color, b?: Color) => (typeof a === 'number' || a === undefined || typeof b === 'number' || b === undefined ? a === b : a.every((v, i) => v === b[i]))
const sameStyle = (a: Style, b: Style) =>
  sameColor(a.fg, b.fg) && sameColor(a.bg, b.bg) && a.bold === b.bold && a.dim === b.dim && a.italic === b.italic && a.underline === b.underline && a.strike === b.strike && a.inverse === b.inverse

/** 解析停在哪里：已经换过行、不再变的行，正在长的那一行，此刻的样式，回车之后的覆盖，末尾没到齐的半截转义。 */
interface Progress {
  text: string
  done: Line[]
  line: Line
  style: Style
  overwrite: boolean
  pending: string
}

const fresh = (): Progress => ({ text: '', done: [], line: [], style: {}, overwrite: false, pending: '' })

/**
 * 把一段文字接着解析下去。following 时末尾没到齐的转义留到下一段，到齐了才拆得开；它在下一段的前面接上，所以一段段
 * 喂进来与一次喂全文得出同样的行。末尾的 \r 不必留：它只记下“再写字时先清掉这一行”，下一段若以 \n 开头，这一行
 * 原样换行、记号随之作废，与 \r\n 相同。
 */
function feed(progress: Progress, chunk: string, following: boolean): void {
  const source = progress.pending + chunk
  progress.text += chunk
  progress.pending = ''
  let last = 0
  const write = (piece: string) => {
    if (piece === '') return
    if (progress.overwrite) {
      progress.line = []
      progress.overwrite = false
    }
    const tail = progress.line[progress.line.length - 1]
    if (tail !== undefined && sameStyle(tail.style, progress.style)) tail.text += piece
    else progress.line.push({ text: piece, style: progress.style })
  }
  for (const match of source.matchAll(TOKEN)) {
    write(source.slice(last, match.index))
    last = match.index + match[0].length
    if (match[4] !== undefined) {
      if (following) progress.pending = match[0]
    } else if (match[2] !== undefined) {
      progress.done.push(progress.line)
      progress.line = []
      progress.overwrite = false
    } else if (match[3] !== undefined) progress.overwrite = true
    else if (match[1] !== undefined) {
      const sgr = SGR.exec(match[1])
      if (sgr !== null) progress.style = applySgr(progress.style, sgr[1])
    }
  }
  write(source.slice(last))
}

/**
 * 整段文字拆成行。样式跨行延续（上一行开着的红色，下一行还是红的）；回车（\r）把光标挪回行首，之后写下的文字盖掉这一行
 * 原来的（进度条一遍遍重写同一行）；\r\n 与 \n 是换行。返回的行数等于文字按 \n 切开的份数，所以渲染时用 \n 连起来
 * 就是原来的行结构。末尾没到齐的转义不显示。
 */
export function parseAnsi(text: string): Line[] {
  const progress = fresh()
  feed(progress, text, false)
  return [...progress.done, progress.line]
}

/**
 * 跟着一段正在长的文字读：交回的函数每次收到此刻的全文，与 parseAnsi 得出同样的行。新的全文接在上一次的后面时，只解析
 * 新长出来的一段，已经换过行的行原样交回（同一个数组，渲染据此跳过它们）；正在长的那一行每次交一份新的。新的全文不是
 * 接在后面（整段换掉、被裁掉开头）时从头解析一次。
 */
export function ansiReader(): (text: string) => Line[] {
  let progress = fresh()
  return (text) => {
    if (!text.startsWith(progress.text)) progress = fresh()
    if (text.length > progress.text.length) feed(progress, text.slice(progress.text.length), true)
    return [...progress.done, progress.line.map((run) => ({ ...run }))]
  }
}

/** 这一行里有没有看得见的字：只有转义、没有字的行是空行。 */
export const isBlank = (line: Line) => line.every((run) => run.text.trim() === '')

// 调色板的前十六个按壳的明暗两套写成类名：浅色取在 muted 底上读得下的一档（实测对比度多在 4.4–7.1，最低的亮品红约
// 4.3），深色取亮一些的一档（都在 5.7 以上）。
// 类名必须是完整的字面量，Tailwind 才扫得到。黑与白随明暗换成“深”与“浅”，亮黑是次要的灰，用壳自己的令牌。
const FG = [
  'text-zinc-900 dark:text-zinc-200',
  'text-red-700 dark:text-red-300',
  'text-green-800 dark:text-green-400',
  'text-yellow-800 dark:text-yellow-400',
  'text-blue-700 dark:text-blue-300',
  'text-fuchsia-700 dark:text-fuchsia-300',
  'text-cyan-800 dark:text-cyan-400',
  'text-zinc-600 dark:text-zinc-100',
  'text-muted-foreground',
  'text-red-600 dark:text-red-200',
  'text-green-700 dark:text-green-300',
  'text-yellow-700 dark:text-yellow-300',
  'text-blue-600 dark:text-blue-200',
  'text-fuchsia-600 dark:text-fuchsia-200',
  'text-cyan-700 dark:text-cyan-300',
  'text-foreground',
] as const
// 背景是淡的底色，前景照常读得出；亮色比普通色深一档。
const BG = [
  'bg-zinc-300 dark:bg-zinc-700',
  'bg-red-200 dark:bg-red-900',
  'bg-green-200 dark:bg-green-900',
  'bg-yellow-200 dark:bg-yellow-900',
  'bg-blue-200 dark:bg-blue-900',
  'bg-fuchsia-200 dark:bg-fuchsia-900',
  'bg-cyan-200 dark:bg-cyan-900',
  'bg-zinc-100 dark:bg-zinc-600',
  'bg-zinc-400 dark:bg-zinc-600',
  'bg-red-300 dark:bg-red-800',
  'bg-green-300 dark:bg-green-800',
  'bg-yellow-300 dark:bg-yellow-800',
  'bg-blue-300 dark:bg-blue-800',
  'bg-fuchsia-300 dark:bg-fuchsia-800',
  'bg-cyan-300 dark:bg-cyan-800',
  'bg-white dark:bg-zinc-500',
] as const

// 反色时前景色成了底：要实心的、与前景同一档的色，上面写默认的背景色（用淡底，字就看不清了）。
const SOLID = [
  'bg-zinc-900 dark:bg-zinc-200',
  'bg-red-700 dark:bg-red-300',
  'bg-green-800 dark:bg-green-400',
  'bg-yellow-800 dark:bg-yellow-400',
  'bg-blue-700 dark:bg-blue-300',
  'bg-fuchsia-700 dark:bg-fuchsia-300',
  'bg-cyan-800 dark:bg-cyan-400',
  'bg-zinc-600 dark:bg-zinc-100',
  'bg-muted-foreground',
  'bg-red-600 dark:bg-red-200',
  'bg-green-700 dark:bg-green-300',
  'bg-yellow-700 dark:bg-yellow-300',
  'bg-blue-600 dark:bg-blue-200',
  'bg-fuchsia-600 dark:bg-fuchsia-200',
  'bg-cyan-700 dark:bg-cyan-300',
  'bg-foreground',
] as const

const rgb = (color: readonly [number, number, number]) => `rgb(${color.join(' ')})`

/*
 * 程序自己给的 rgb（256 色表 16 号以后、真彩色）是按它以为的终端底色挑的：IPython 的回溯用 38;5;28（深绿）写关键字，在深色的
 * 底上读不出来（对比度 2.3）。所以没有同时指定底色时，把它的亮度收进当前明暗读得下的区间，色相与饱和度不动：浅色最亮 0.5、
 * 深色最暗 0.8（oklch 的 L；在壳的浅色与深色 muted 底上，对 6000 个随机色与 256 色表的最差对比度分别是 4.9 与 5.0）。
 * 这与 VS Code 终端默认的 minimumContrastRatio 4.5 是同一个办法。light-dark() 读壳在根上写的 color-scheme。
 * 同时指定了前景与底色的一对，是程序自己配好的，原样交出。
 */
const readable = (color: readonly [number, number, number]) => `light-dark(oklch(from ${rgb(color)} min(l, 0.5) c h), oklch(from ${rgb(color)} max(l, 0.8) c h))`

/** 一份样式画成什么：调色板里的色用类名（随明暗换），程序自己给的 rgb 用行内样式（它选的就是它要的）。 */
export function look(style: Style): { className?: string; style?: CSSProperties } {
  let { fg, bg } = style
  // 反色把前景与背景对调；没有指定的一边是默认的前景与背景。
  const classes: string[] = []
  const css: CSSProperties = {}
  const place = (role: 'fg' | 'bg', color: Color | 'default-fg' | 'default-bg' | undefined, solid = false) => {
    if (color === undefined) return
    if (color === 'default-fg') classes.push(role === 'fg' ? 'text-foreground' : 'bg-foreground')
    else if (color === 'default-bg') classes.push(role === 'fg' ? 'text-background' : 'bg-background')
    else if (typeof color === 'number') classes.push(role === 'fg' ? FG[color] : solid ? SOLID[color] : BG[color])
    else if (role === 'fg') css.color = bg === undefined && !style.inverse ? readable(color) : rgb(color)
    else css.backgroundColor = rgb(color)
  }
  if (style.inverse) {
    place('fg', bg ?? 'default-bg')
    place('bg', fg ?? 'default-fg', true)
  } else {
    place('fg', fg)
    place('bg', bg)
  }
  if (style.bold) css.fontWeight = 600
  if (style.dim) css.opacity = 0.7
  if (style.italic) css.fontStyle = 'italic'
  if (style.underline || style.strike) css.textDecorationLine = [style.underline && 'underline', style.strike && 'line-through'].filter(Boolean).join(' ')
  return {
    ...(classes.length > 0 && { className: classes.join(' ') }),
    ...(Object.keys(css).length > 0 && { style: css }),
  }
}

/** 一行的各段；没有样式的段就是一段裸文字，不多包一层元素。 */
export function Runs({ line }: { line: Line }) {
  return line.map((run, index) => {
    const props = look(run.style)
    return props.className === undefined && props.style === undefined ? <Fragment key={index}>{run.text}</Fragment> : <span key={index} {...props}>{run.text}</span>
  })
}

// 一行按它的数组认：跟着长的文字里换过行的行是同一个数组，不重画；只有正在长的那一行每次是新的。
const LineRuns = memo(Runs)

/** 几行，行与行之间是原来的换行：选中复制得到的是没有转义的原文。 */
function Lines({ lines }: { lines: Line[] }) {
  return lines.map((line, index) => (
    <Fragment key={index}>
      {index > 0 && '\n'}
      <LineRuns line={line} />
    </Fragment>
  ))
}

// 一组至少这么多行：凑满的组整组不再变，渲染与排版都只碰最后一组。
const GROUP = 100

/**
 * 跟着长的行分成组：换过行的行每凑满 GROUP 行、并且停在有字的一行上，收成一组，此后是同一个数组；剩下的连同正在长的
 * 那一行是最后一组。组画成块：最后一行变的时候，浏览器只重排最后一块，不重排整段（一段里几千行同在一处排版时，改一个
 * 字也要重排全部）。只在有字的行上收住，是因为块末尾的空行浏览器不画：空行落在块中间或开头，画得出来，复制时块与块之间
 * 补的那一个换行也正好是原来那一个。交回的函数每次收到 ansiReader 交出的行；行从头解析过（第一行换了）时组也重凑。
 */
export function ansiGroups(): (lines: Line[]) => Line[][] {
  let settled: Line[][] = []
  let end = 0
  return (lines) => {
    if (end > 0 && settled[0][0] !== lines[0]) {
      settled = []
      end = 0
    }
    // 最后一行在长，不进收住的组：所以收住的组只到倒数第二行。
    for (let close = end + GROUP; close < lines.length; close++) {
      if (lines[close - 1].length > 0) {
        settled.push(lines.slice(end, close))
        end = close
        close += GROUP - 1
      }
    }
    return [...settled, lines.slice(end)]
  }
}

// 一组按它的数组认：收住的组是同一个数组，不重画。
const Group = memo(function Group({ lines }: { lines: Line[] }) {
  return (
    <span className="block">
      <Lines lines={lines} />
    </span>
  )
})

/**
 * 占满整行的终端输出：等宽、保留空格与缩进、放不下就折行。不套阅读的行宽：终端输出按程序自己的列宽排（常常八十列
 * 以上），折到阅读宽度会把分隔线与表格折成两半。framed 时自带底色；追加的文字已经在一块有底色的滚动区里，不再画第二层。
 */
export function Terminal({ text, framed }: { text: string; framed: boolean }) {
  // 终端输出常是一段正在长的此刻：跟着它读，每长一段只解析新的一段、只重画最后一组（defaults.rst 的“终端输出”）。
  const [read] = useState(ansiReader)
  const [group] = useState(ansiGroups)
  const groups = useMemo(() => group(read(text)), [read, group, text])
  return (
    <pre className={`w-full font-mono text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere${framed ? ' rounded-md bg-muted p-3' : ''}`}>
      {groups.map((lines, index) => (
        <Group key={index} lines={lines} />
      ))}
    </pre>
  )
}

/**
 * 一行高的地方（单元格、回执）的终端输出：从开头那一行有字的排起（终端输出常以只有复位转义的行开头），末尾没有字的
 * 行不要，不折行，带着颜色。裁与量是那一处的窗的事（shape-value.tsx 的 Peek）：只剩一行有字时窗放得下，不成按钮。
 * 不换等宽字体：一行里混进另一种字体，行框被它的字形度量撑得比窗的一行高，放得下的一行也会量成放不下。
 */
export function TerminalLine({ text }: { text: string }) {
  const lines = useMemo(() => parseAnsi(text), [text])
  let start = 0
  while (start < lines.length && isBlank(lines[start])) start++
  let end = lines.length
  while (end > start && isBlank(lines[end - 1])) end--
  return (
    <span className="whitespace-pre">
      <Lines lines={lines.slice(start, end)} />
    </span>
  )
}
