/*
 * 这一生的格子，一格一行（docs/explanation/history.rst 的“每一格的状态与时刻：覆盖之前留下”）。先取整列，之后每来一张新票只补
 * 手上最后一格起的那几行；最近一格照槽位随时更新，不为它去取。
 *
 * 槽位上看到过的也留着：它被覆盖、补的那几行还没到之间，那一行不会先没了再出现。
 */
import { invokeCommand } from '@hypermorph/state'
import { type Dispatch, type SetStateAction, useEffect, useMemo, useRef, useState } from 'react'

import { useBaseUrl, useCaller } from '@/components/live/watching'
import { firstLine, type Line } from '@/biz/kernel'

import { readFailure } from './read-failure'
import { commandOf, type Kernel, type Shown } from './use-kernel'

/** era 是哪一生的：格子号每一生从头数，换了一生，手上的都不作数。 */
interface Book {
  era: string | null
  lines: ReadonlyMap<number, Line>
  /** 整列到过了；在那以前手上至多只有槽位上的一格。 */
  filled: boolean
  failure: string | null
}

const fresh = (era: string | null): Book => ({
  era,
  lines: new Map(),
  filled: false,
  failure: null,
})

/** 结束了的一行不再变：晚到的、说它还在跑的那一份盖不掉它。 */
function merged(lines: ReadonlyMap<number, Line>, incoming: readonly Line[]) {
  const next = new Map(lines)
  for (const line of incoming) {
    const had = next.get(line.number)
    if (had === undefined || had.finished === null) next.set(line.number, line)
  }
  return next
}

const NOTHING: Omit<Shown, 'error' | 'output'> = {
  number: null,
  ticket: null,
  status: null,
  started: null,
  finished: null,
  asleep: null,
  source: '',
}

export interface Contents {
  lines: readonly Line[]
  /** 最后一格的号：0 是这一生还没有格子，null 是还不知道。 */
  last: number | null
  /** 整列还在路上。先画槽位上那一格，后到的各行会把它顶下去。 */
  pending: boolean
  /** 守护进程太旧，对象上没有这条命令。 */
  unsupported: boolean
  /** 最近一次没有取成的原因。已经列出的各行还作数，下一格来时从缺的那里接着取。 */
  failure: string | null
  retry: () => void
}

/** 槽位上的一格在列表里的那一行；排着队的还没有号，不成一行。 */
function useCurrentLine(slot: Shown | null): Line | null {
  const { number, ticket, status, started, finished, asleep, source } = slot ?? NOTHING
  return useMemo(
    () =>
      number === null
        ? null
        : { number, ticket, status, started, finished, asleep, head: firstLine(source) },
    [number, ticket, status, started, finished, asleep, source],
  )
}

/** 去取，写进 setBook；交回重试。stale 变了就有新的一行要补。 */
function useFetching(
  { id, era }: Kernel,
  { ready, stale }: { ready: boolean; stale: unknown },
  setBook: Dispatch<SetStateAction<Book>>,
): () => void {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [retries, setRetries] = useState(0)
  /** 取到过第几格：它取的时候可能还在跑，所以下一次从它取起。 */
  const reached = useRef({ era, upTo: 1 })
  useEffect(() => {
    if (!ready) return
    if (reached.current.era !== era) reached.current = { era, upTo: 1 }
    const first = reached.current.upTo
    let alive = true
    const update = (edit: (base: Book) => Book) => {
      if (alive) setBook((last) => edit(last.era === era ? last : fresh(era)))
    }
    invokeCommand(id, 'contents', { first }, { caller, baseUrl }).then(
      ({ value }) => {
        const lines = value as unknown as Line[]
        if (alive) reached.current = { era, upTo: lines.at(-1)?.number ?? first }
        update((base) => ({
          ...base,
          lines: merged(base.lines, lines),
          filled: true,
          failure: null,
        }))
      },
      (error: unknown) => update((base) => ({ ...base, failure: readFailure(error) })),
    )
    return () => {
      alive = false
    }
    // stale 与 retries 不在函数里用：来了新的一格，或者没有取成时人按了重试。
  }, [id, caller, baseUrl, ready, era, setBook, stale, retries])
  return () => setRetries(retries + 1)
}

/** 这一生的那一本，槽位上那一格的一行总在里面。 */
function useBook({ era, slot }: Kernel) {
  const [book, setBook] = useState(() => fresh(era))
  const here = book.era === era ? book : fresh(era)
  const current = useCurrentLine(slot)
  if (current !== null && here.lines.get(current.number) !== current)
    setBook({ ...here, lines: new Map(here.lines).set(current.number, current) })
  return [here, setBook] as const
}

export function useContents(kernel: Kernel): Contents {
  const { live, slot } = kernel
  const [{ lines: held, filled, failure }, setBook] = useBook(kernel)
  const command = commandOf(live, 'contents')
  const ready = command?.available === true
  const retry = useFetching(kernel, { ready, stale: slot?.ticket }, setBook)

  const lines = useMemo(() => [...held.values()].sort((a, b) => a.number - b.number), [held])
  return {
    lines,
    last: lines.at(-1)?.number ?? (filled ? 0 : null),
    pending: ready && !filled && failure === null,
    unsupported: live.view !== null && command === undefined,
    failure,
    retry,
  }
}
