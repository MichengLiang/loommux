/*
 * 一格或一眼的原文：给并排对照醒来那一页省略了什么。
 *
 * 按票号取。这一页是哪一格的，门写在响应头上；别人后来交了一格，槽位上的就不是这一格了，照槽位读会读成别人的那一格。
 * 历史里按票号取得回那一格（keeper/kernel.py 的 history(ticket=…)）。一眼不进历史、接着等的那一页没有票，这两种回退到槽位。
 * 槽位还认这一格时原文就在手上：不问历史，也不轮询——历史是给“槽位已经不认它了”准备的。
 * 槽位不认它了、历史还在路上时，画的是槽位还认它时的最后那一份：取回来的是同一张票、同一段正文，中间换成一句“正在取”
 * 只是把读者正在看的东西拿走再放回来（见 byTicket 的 last）。
 */
import { invokeCommand } from '@hypermorph/state'
import type { ObjectView } from '@hypermorph/view'
import { useEffect, useState } from 'react'

import { Following } from '@/components/live/shape-value'
import { commandFailure, useLive } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'

import type { Route, Slot } from './door'
import type { Cell, Entry } from './kernel'
import { lines } from './lines'
import { Parts } from './parts'
import { type Segment, segmentsOf, terminal } from './segments'
import { fieldOf } from './view'

/** 这一栏画什么、没有内容时说什么、头里写哪个票号。 */
interface Shown {
  /** 一串分段，字与图按先后。 */
  parts: readonly Segment[]
  empty: string
  ticket: string | null
}

/**
 * 同一份原文：票号、正文、没有内容时那句话都一样。Shown 每帧都是新对象，只能按值比；正文只在末尾长，图不变，段数与终端
 * 原文都一样就是同一份。
 */
function sameShown(left: Shown | null, right: Shown): boolean {
  return (
    left !== null &&
    left.ticket === right.ticket &&
    left.empty === right.empty &&
    (left.parts === right.parts ||
      (left.parts.length === right.parts.length && terminal(left.parts) === terminal(right.parts)))
  )
}

type Fetched =
  | { kind: 'pending' }
  | { kind: 'entry'; entry: Entry }
  | { kind: 'missing' }
  | { kind: 'failed'; message: string }

/** 这一格还没写下输出时再问几次：记录线程与守护者的读者各自收到收尾消息，两边没有先后。 */
const RETRIES = 40
const PAUSE = 100

/** 还在跑的那两种状态：这时历史里本来就没有输出，等它写上是等不到的。 */
const RUNNING = new Set(['queued', 'running'])

/**
 * 输出为空时说清是哪一种空：还在排队或正在跑（还没有东西可写），还是已经跑完、一个字都没打（真的没有输出）。
 * 两者写成同一句“还没有写下输出（它正在跑，或进程死在这一格）”，会把跑完的 ``x = 1`` 说成没跑完。
 */
function emptyOf(cell: Cell): string {
  if (RUNNING.has(cell.status)) return '这一格还没有写下输出（它还在排队或正在跑）。'
  if (cell.status === 'lost') return '这一格没有输出（进程死在这一格）。'
  return '这一格没有输出。'
}

/**
 * 凭票号从这一生的历史里取回那一格；票号为 null 时不动。
 *
 * 为什么要轮询：一格结束以后，把输出写进历史的是 kernel 里的记录线程，而这里读的是守护者；两边各自收到收尾消息，
 * 没有先后（Python 那一侧的 observer/waiting.py 的 _recall 为同一件事也是短轮询）。但只在这一格**已经结束**时才追：还在槽位上
 * 时它根本不会被问（Original 不把票号交进来，原文就在槽位上），而槽位已经被后来的格子占了，说明它的收尾消息早已发出，
 * 记录线程随后就会写下——所以问到写下的那一刻为止。
 */
function useEntry(kernel: string, ticket: string | null): Fetched {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [got, setGot] = useState<{ ticket: string; result: Fetched } | null>(null)
  useEffect(() => {
    if (ticket === null) return
    let alive = true
    void (async () => {
      for (let attempt = 0; alive; attempt += 1) {
        try {
          const { value } = await invokeCommand(kernel, 'history', { ticket }, { caller, baseUrl })
          const entries = value as unknown as Entry[]
          if (!alive) return
          if (entries.length === 0) {
            setGot({ ticket, result: { kind: 'missing' } })
            return
          }
          if (entries[0].output !== null || attempt === RETRIES) {
            setGot({ ticket, result: { kind: 'entry', entry: entries[0] } })
            return
          }
        } catch (error) {
          if (alive) {
            setGot({ ticket, result: { kind: 'failed', message: commandFailure(error).message } })
          }
          return
        }
        await new Promise((resolve) => setTimeout(resolve, PAUSE))
      }
    })()
    return () => {
      alive = false
    }
  }, [kernel, ticket, caller, baseUrl])
  if (got === null || got.ticket !== ticket) return { kind: 'pending' }
  return got.result
}

/** 这一页的原文从哪儿来：哪一页、哪一格的票，以及槽位此刻还认不认它。 */
interface Page {
  /** 敲的是哪条路；门没有交回一页（slot 是 null）时，读法按它回退。 */
  route: Route | null
  slot: Slot | null
  /** 这一页是哪一格的票；一眼、接着等那两页没有票，是 null。 */
  ticket: string | null
  /** 槽位还认这一格时，槽位上那一格（原文与空话都看它）；不认、或这一页没有票时是 null。 */
  held: Cell | null
}

/**
 * 按票号取的那一份。槽位还认这一格（held 不是 null）时原文就在它身上，是此刻最新的一份；其余才走历史那几条。
 *
 * 先看手上就有的，取不回来才说清楚是不在历史里、还没取回来、取失败，还是历史里还没有写下，别混成一句。
 *
 * 还在取的那一段画 last：上一次落定的那一份，同一张票的原文。取回来的是同一段正文，先画“正在取”等于把读者正在看的东西
 * 拿走再放回来（实测 2 帧、16ms；记录线程滞后时这一段能拖到 4 秒）。手上没有（这一页不是从槽位上过来的）才说正在取。
 */
function byTicket({
  fetched,
  held,
  output,
  ticket,
  last,
}: {
  fetched: Fetched
  held: Cell | null
  output: unknown
  ticket: string
  last: Shown | null
}): Shown {
  if (held !== null)
    return {
      parts: segmentsOf(output),
      empty: emptyOf(held),
      ticket,
    }
  if (fetched.kind === 'entry' && fetched.entry.output !== null)
    return { parts: fetched.entry.output, empty: '这一格没有输出。', ticket }
  if (fetched.kind === 'pending')
    return last !== null && last.ticket === ticket
      ? last
      : { parts: [], empty: '正在凭票号取这一格的原文…', ticket }
  if (fetched.kind === 'missing')
    return { parts: [], empty: '这一格不在这一生的历史里（被中止，或属于上一生）。', ticket }
  if (fetched.kind === 'failed') return { parts: [], empty: fetched.message, ticket }
  // 能走到这里，槽位一定已经不认这一格了；kernel 一次只执行一格、忙时拒收，所以槽位被换掉说明它必然已经结束。
  // 只说历史里还没有写下，不说它正在跑——那句在这里不成立。
  return { parts: [], empty: '历史里还没有写下这一格的输出。', ticket }
}

/** 回退到槽位：一眼与接着等的那两页没有票可依，读的就是槽位上的那一份。 */
function bySlot(cell: Cell | null, output: unknown): Shown {
  return {
    parts: segmentsOf(output),
    empty:
      cell === null
        ? '这一格交出去的原文，整段都在这儿；对面是它经过门之后的样子。'
        : emptyOf(cell),
    ticket: cell?.ticket ?? null,
  }
}

/** 槽位里的那一格；视图还没到、或这一生还没有它时是 null。 */
function cellOf(view: ObjectView | null, field: string): Cell | null {
  return (fieldOf(view, field)?.value ?? null) as Cell | null
}

/**
 * 这一页的原文从哪来：有票的那一页按票号，其余读槽位（一眼读 glance，别的读 cell）。
 *
 * 门说了画的是哪一格就听它的；门没说（根本没交回一页，比如一眼被拒）就按敲的那条路读：问的是一眼就看上一眼，问的是
 * 一格就看槽位。这不是给 slot 编默认值——那是「哪一格」的答案；这是「没有这一页」时的读法。
 */
function read(view: ObjectView | null, page: Page, fetched: Fetched, last: Shown | null): Shown {
  const slot = page.slot ?? (page.route === 'look' ? 'look' : 'cell')
  if (slot === 'cell' && page.ticket !== null)
    return byTicket({
      fetched,
      held: page.held,
      output: fieldOf(view, 'output')?.value,
      ticket: page.ticket,
      last,
    })
  const glance = slot === 'look'
  return bySlot(
    cellOf(view, glance ? 'glance' : 'cell'),
    fieldOf(view, glance ? 'glance_output' : 'output')?.value,
  )
}

export function Original({
  kernel,
  route,
  slot,
  ticket,
}: {
  kernel: string
  route: Route | null
  slot: Slot | null
  ticket: string | null
}) {
  const live = useLive(kernel)
  const cell = cellOf(live.view, 'cell')
  /*
   * 「槽位还认这一格吗」只判这一次：held 不是 null 就是认。认的时候原文就在槽位上，而且是此刻最新的一份（还在跑时更该
   * 看它），不必问历史，也不轮询；不认（别人交了下一格，或这一格属于上一生）才凭票号去取。两处各自推导同一个谓语时，
   * 正确性还得靠分支顺序替人看着。
   */
  const held = slot === 'cell' && cell?.ticket === ticket ? cell : null
  const fetched = useEntry(kernel, held === null ? ticket : null)
  /*
   * 上一次落定的那一份，按票号留着：槽位被后来的格子占了以后，历史还在路上的那一段先画它（byTicket 的 last），取回来
   * 再换成历史里的那一份。
   * 用 state 不用 ref：它决定画什么，ref 在 React 眼里不是渲染的输入；而且它必须在下一次渲染开始之前就写好——held 变
   * null 的那一次可能紧跟在一次输出之后，等 effect 去抄，那一帧已经闪过去了。只在槽位还认这一格时记：那一刻手上的原文
   * 最新、最全（还在跑时更是），也是它滑走前的最后一份。票号对不上就不用它，所以换票号不必另写一个清的动作。
   */
  const [kept, setKept] = useState<Shown | null>(null)
  const shown = read(live.view, { route, slot, ticket, held }, fetched, kept)
  if (held !== null && !sameShown(kept, shown)) setKept(shown)
  // 行数与字数照终端那一页数：一张图算它占位符的那一行。
  const text = terminal(shown.parts)
  return (
    <section aria-label="原文" className="space-y-2">
      <h2 className="text-muted-foreground flex flex-wrap gap-x-3 text-sm">
        <span>原文</span>
        {shown.ticket === null ? null : <span className="font-mono">{shown.ticket}</span>}
        {/* 行数与字数只在真的有原文时才有意义：没有内容时报「0 行，0 字」是噪声。 */}
        {shown.parts.length === 0 ? null : (
          <span>
            {lines(text).length} 行，{text.length} 字
          </span>
        )}
      </h2>
      {shown.parts.length === 0 ? (
        <p className="text-muted-foreground text-sm">{shown.empty}</p>
      ) : (
        <Following label="原文的输出">
          <Parts parts={shown.parts} />
        </Following>
      )}
    </section>
  )
}
