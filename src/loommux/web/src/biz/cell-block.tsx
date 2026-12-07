/*
 * 一格的样子：像 notebook 那样写 In [n]，下面是代码，再下面是原文。原文整段，不按 8,192 token 交付：人在浏览器里自己会
 * 滚（docs/explanation/doors.rst 的“Agent 那扇门与自己的页面”），交付规则只在 Agent 那一页上。
 *
 * 三种来路共用这一份画法：对象槽位里的那一格（随观察更新，带状态，带 kernel 打在消息头里的两个时刻）、这一生历史里的
 * 一格（只有输入与完整输出），以及点了历史里一格而它没有东西（没取回来、这一生根本没有）。同一格在两处要长得一样，
 * 否则翻历史就像在看另一件东西；不一样的地方也来自事实本身：历史库不记状态与时刻，那一格的头部就不写状态与耗时，不替
 * 它编一个。
 *
 * 骨架（section + 标题行 + 标题行与代码之间的那一段）只写在这里：点了空的一格时要画的，是同一块骨头少一段正文，不是另
 * 一块长得像的。把骨架交给邻居自己拼，就把「一块」这个事实拆成了三处。
 */
import type { FieldView, Shape } from '@hypermorph/view'
import { type ReactNode, useState } from 'react'

import { Following } from '@/components/live/shape-value'
import { Button } from '@/components/ui/button'

import { useNow } from './ago'
import { formatDuration } from './duration'
import type { Cell, Entry } from './kernel'
import { lines } from './lines'
import { Parts } from './parts'
import { type Segment, segmentsOf, tail, terminal } from './segments'
import { memberOf, said } from './view'

/** 一格的提示符：开始执行以前没有格子号，写空白，像 Jupyter 里排着队的格子；一眼不进历史，没有号。 */
function prompt(cell: Cell, glance: boolean): string {
  if (glance) return '看一眼'
  return `In [${cell.number ?? ' '}]:`
}

const instant = (iso: string | null): number | null => (iso === null ? null : Date.parse(iso))

function Took({ seconds }: { seconds: number }) {
  return <span className="text-muted-foreground tabular-nums">{formatDuration(seconds)}</span>
}

/** 还在跑的一格：每秒把此刻往前挪一次，读的人看着它数。一结束这个件就换成定数，定时器随之消失。 */
function RunningSince({ started }: { started: number }) {
  const now = useNow(1000)
  return <Took seconds={(now - started) / 1000} />
}

/**
 * 一格的耗时。结束的一格两个时刻都来自 kernel 打在消息头里的 date（ISO 带时区），那是 kernel 里执行的时间，不含排队
 * 与守护者的来回。还在跑的一格不是这样：它的“现在”来自浏览器这台机器的钟（RunningSince → useNow(1000)），而这个守护者
 * 会绑在局域网上给别的机器读，两台机器的钟可能不同，所以那个数只是这一侧看到的时长。
 *
 * 排着队、还没开始的一格没有这个数。数字用 tabular-nums：它每秒都在变，不该推着同一行的字左右跳。
 */
function LiveDuration({ cell }: { cell: Cell }) {
  const started = instant(cell.started)
  if (started === null) return null
  if (cell.status === 'running') return <RunningSince started={started} />
  const finished = instant(cell.finished)
  if (finished === null) return null
  return <Took seconds={(finished - started) / 1000} />
}

/**
 * 标题行：左边这一格是谁，右端是这一块的动作用（历史、回到此刻）；动作用的人自己放。
 *
 * 不出口：标题行是「一块」的一半，谁拿到它就会自己拼外壳。调用方要的那几样（aside、above）已经由 CellBlock 收下。
 */
function Head({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <h3 className="flex flex-wrap items-baseline gap-x-3 font-mono text-sm">{children}</h3>
      {aside === undefined ? null : <div className="flex flex-wrap items-start gap-1">{aside}</div>}
    </div>
  )
}

function LiveHead({ cell, shape, glance }: { cell: Cell; shape: Shape; glance: boolean }) {
  return (
    <>
      <span className="text-primary font-semibold">{prompt(cell, glance)}</span>
      <span className="text-muted-foreground">{cell.ticket}</span>
      <span>{said(memberOf(shape, 'status'), cell.status)}</span>
      <LiveDuration cell={cell} />
      {cell.full_output ? <span className="text-muted-foreground">完整输出</span> : null}
    </>
  )
}

/** 历史里的一格：票号可能认不出（不经过守护者的格子），状态与耗时则根本没有。 */
function EntryHead({ entry }: { entry: Entry }) {
  return (
    <>
      <span className="text-primary font-semibold">In [{entry.number}]</span>
      {entry.ticket === null ? null : <span className="text-muted-foreground">{entry.ticket}</span>}
      <span className="text-muted-foreground">取自历史</span>
    </>
  )
}

function Source({ text }: { text: string }) {
  return (
    <pre className="bg-muted/60 w-full rounded-md p-3 font-mono text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere">
      {text}
    </pre>
  )
}

function Output({ parts, label }: { parts: readonly Segment[]; label: string }) {
  if (parts.length === 0) return null
  return (
    <Following label={label}>
      <Parts parts={parts} />
    </Following>
  )
}

/**
 * 历史里一格的输出读的地方：从第一行读起，不跟着谁走。
 *
 * 为什么不复用 Following：那是给还在长的那一格写的（initial: 'instant'，一挂上就贴底，也就是盯着末尾）；旧的一格是从头
 * 读的。两种阅读姿态，滚动区就该是两种。里面仍是同一个 Terminal，颜色与折行那一层没有第二份。
 *
 * 高度、底色、内边距、aria-label、data-scroll-region、焦点圈都照 SDK 的 Following 抄：同一个页面上的滚动区不该长得不
 * 一样。那一份改了这里要跟着改，与 duration.ts 那条是同一种债。SDK 用 div 加 role="region"，这里用 section 加 aria-label：
 * 有名字的 section 本来就是 region，而副本里那份不在页面工程的 lint 范围内，这里得自己说对。
 *
 * tabIndex 在这里挨了一句 lint：键盘用户不聚焦这块区域就滚不动（axe 的 scrollable-region-focusable），所以它不是装饰。
 */
function Still({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 见上：聚焦是为了让键盘能滚。
      tabIndex={0}
      data-scroll-region
      aria-label={label}
      className="max-h-96 w-full overflow-y-auto rounded-md bg-muted outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <div className="p-3">{children}</div>
    </section>
  )
}

function Read({ parts, label }: { parts: readonly Segment[]; label: string }) {
  if (parts.length === 0) return null
  return (
    <Still label={label}>
      <Parts parts={parts} />
    </Still>
  )
}

/** 槽位上的输出那一栏：一串分段（追加到一半也可能是空的）与它在声明处的名字。 */
function outputOf(field: FieldView | undefined): { parts: Segment[]; label: string } {
  return {
    parts: segmentsOf(field?.value),
    label: field?.title ?? '输出',
  }
}

/*
 * 历史里一格的输出可以几十万字符：整段排出来，浏览器要为它建几十万个节点，首帧与滚动都卡。默认只画最后 200 行，前面还有
 * 多少行写成按钮，点开才整段排。这是给人看的这一侧自己的防护，与 Python 那侧 8,192 token 的交付上界无关：那个上界是给读
 * 那一页的 Agent 的，不是给人的。
 */
const TAIL = 200

function EntryOutput({ output }: { output: Segment[] | null }) {
  const [whole, setWhole] = useState(false)
  /*
    历史里没有输出有两种，说法不能混：根本没有写下（记录线程没赶上，或进程死在这一格），与写下了空字符串（这一格跑完了，
    什么都没打）。都不画会让人以为这一块坏了；写成同一句会把跑完的格子说成没跑完。
  */
  if (output === null)
    return <p className="text-muted-foreground text-sm">这一格还没有写下输出。</p>
  if (output.length === 0) return <p className="text-muted-foreground text-sm">这一格没有输出。</p>
  // 数的是终端那一页的行：一张图算它占位符的那一行。
  const shown = lines(terminal(output))
  if (whole || shown.length <= TAIL) return <Read parts={output} label="输出" />
  return (
    <div className="space-y-2">
      <Button variant="ghost" size="sm" onClick={() => setWhole(true)}>
        前面还有 {shown.length - TAIL} 行
      </Button>
      <Read parts={tail(output, TAIL)} label="输出" />
    </div>
  )
}

/** 槽位里的那一格：随观察更新。还没有格子时什么都不画，卡片上那一块本来就只在有过格子以后才有。 */
function LiveCell({
  slot,
  output,
  glance,
  busy,
  aside,
  above,
}: {
  slot: FieldView | undefined
  output: FieldView | undefined
  glance: boolean
  busy: boolean
  aside?: ReactNode
  above?: ReactNode
}) {
  const cell = (slot?.value ?? null) as Cell | null
  if (slot === undefined || cell === null) return null
  const shown = outputOf(output)
  return (
    <section aria-label={slot.title ?? slot.name} aria-busy={busy} className="space-y-2">
      <Head aside={aside}>
        <LiveHead cell={cell} shape={slot.shape} glance={glance} />
      </Head>
      {above}
      <Source text={cell.source} />
      {cell.error === null ? null : (
        <p className="text-destructive font-mono text-sm wrap-anywhere">{cell.error}</p>
      )}
      <Output parts={shown.parts} label={shown.label} />
    </section>
  )
}

/** 历史里的一格：只有输入与完整输出，所以没有状态、没有错误、没有耗时。 */
function EntryCell({
  entry,
  busy,
  aside,
  above,
}: {
  entry: Entry
  busy: boolean
  aside?: ReactNode
  above?: ReactNode
}) {
  return (
    <section aria-label="取自历史" aria-busy={busy} className="space-y-2">
      <Head aside={aside}>
        <EntryHead entry={entry} />
      </Head>
      {above}
      <Source text={entry.source} />
      {/*
        按格子号重新挂载：展开到整段、滚动到哪里，都是读这一格时的状态，换一格该从头收起。留在这一个件上，读者会看到
        下一格没有折叠按钮、而上一格明明有。
      */}
      <EntryOutput key={entry.number} output={entry.output} />
    </section>
  )
}

/** 屏幕上那一格没有正文：没取回来，或者这一生根本没有它。 */
function AwayCell({
  number,
  why,
  busy,
  aside,
  above,
}: {
  number: number
  why: 'failed' | 'absent'
  busy: boolean
  aside?: ReactNode
  above?: ReactNode
}) {
  /*
    这一块不冒充此刻那一格——点了第 1 格却原地画着第 7 格，比一句“正在取”更让人以为点错了。但这句话只在**慢**的时候
    成立：快的时候，那一句“正在取”本身就是闪的来源（卡片 681 → 266 → 681，为了一行字把整块换掉再换回来）。所以现在
    只有落定的事实才占位：这一生没有这个号，或者那一次没取回来（原话留在面板上）。取数的这一段屏幕不动，点的那一下
    由索引回答（高亮与 aria-pressed 立刻动），读屏靠这一块上的 aria-busy 知道在取。

    “这一生没有这个号”那一句也解释了为什么没有：读者看得见 In[1] 却看不见它，最自然会问的就是“是不是坏了”。
  */
  const line = {
    failed: `In[${number}] 这一格没有取回来：上面是原话。`,
    absent: `这一生没有 In[${number}] 这一格（被中止，或属于上一生）。`,
  }[why]
  return (
    <section aria-label="取自历史" aria-busy={busy} className="space-y-2">
      <Head aside={aside}>
        <span className="text-primary font-semibold">In [{number}]</span>
      </Head>
      {above}
      <p className="text-muted-foreground text-sm">{line}</p>
    </section>
  )
}

/**
 * 一块的来路，见文件头。away 描述的是「这一块为什么没有正文」：没取回来，或者这一生根本没有它。它不是第三种格子，
 * 是同一块骨头没有正文。
 */
export type CellSource =
  | { kind: 'live'; slot: FieldView | undefined; output: FieldView | undefined }
  | { kind: 'entry'; entry: Entry }
  | { kind: 'away'; number: number; why: 'failed' | 'absent' }

/**
 * 一格：标题行、调用方放在标题行与代码之间的那一段（历史的说明与索引）、代码、错误、原文。
 * glance 只影响标题行的写法（一眼没有格子号）；它不进历史，历史里也就没有它的位置。
 * away 没有代码与原文，标题行下面只有一句话；骨架、aside、above 与另外两条来路是同一份。
 *
 * busy：正在取这一块要画的那一格。屏幕不动，读屏要知道它在变——所以这一份状态写在 aria-busy 上，不画成一行字。
 */
export function CellBlock({
  source,
  glance = false,
  busy = false,
  aside,
  above,
}: {
  source: CellSource
  glance?: boolean
  busy?: boolean
  aside?: ReactNode
  above?: ReactNode
}) {
  if (source.kind === 'entry')
    return <EntryCell entry={source.entry} busy={busy} aside={aside} above={above} />
  if (source.kind === 'away')
    return (
      <AwayCell number={source.number} why={source.why} busy={busy} aside={aside} above={above} />
    )
  return (
    <LiveCell
      slot={source.slot}
      output={source.output}
      glance={glance}
      busy={busy}
      aside={aside}
      above={above}
    />
  )
}
