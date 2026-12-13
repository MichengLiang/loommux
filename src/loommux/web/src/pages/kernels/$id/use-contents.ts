/*
 * 这一生的格子，一格一行（docs/explanation/history.rst 的“每一格的状态与时刻：覆盖之前留下”）。先取整列，之后每来一张新票只补
 * 手上最后一格起的那几行；最近一格照槽位随时更新，不为它去取。
 *
 * 槽位上看到过的也留着：它被覆盖、补的那几行还没到之间，那一行不会先没了再出现。
 */
import { invokeCommand } from '@hypermorph/state'
import { useEffect, useMemo, useRef, useState } from 'react'

import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import { firstLine, type Line } from '@/biz/kernel'

import { commandOf, type Kernel, type Shown } from './use-kernel'

/** 哪一次拉起的：格子号每一生从头数，换了一生，手上的都不作数。 */
interface Book {
  launch: number | null
  lines: ReadonlyMap<number, Line>
  /** 整列到过了；在那以前手上至多只有槽位上的一格。 */
  filled: boolean
  failure: string | null
}

const fresh = (launch: number | null): Book => ({
  launch,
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
  source: '',
}

export interface Contents {
  lines: readonly Line[]
  /** 整列还在路上。先画槽位上那一格，后到的各行会把它顶下去。 */
  pending: boolean
  /** 守护进程太旧，对象上没有这条命令。 */
  unsupported: boolean
  failure: string | null
}

/** 槽位上的一格在列表里的那一行；排着队的还没有号，不成一行。 */
function useCurrentLine(slot: Shown | null): Line | null {
  const { number, ticket, status, started, finished, source } = slot ?? NOTHING
  return useMemo(
    () =>
      number === null
        ? null
        : { number, ticket, status, started, finished, head: firstLine(source) },
    [number, ticket, status, started, finished, source],
  )
}

export function useContents({ id, live, launch, slot }: Kernel): Contents {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [book, setBook] = useState(() => fresh(launch))
  const here = book.launch === launch ? book : fresh(launch)
  const current = useCurrentLine(slot)
  if (current !== null && here.lines.get(current.number) !== current)
    setBook({ ...here, lines: new Map(here.lines).set(current.number, current) })

  const command = commandOf(live, 'contents')
  const ready = command?.available === true
  const ticket = slot?.ticket
  /** 取到过第几格：它取的时候可能还在跑，所以下一次从它取起。 */
  const reached = useRef({ launch, upTo: 1 })
  useEffect(() => {
    if (!ready) return
    if (reached.current.launch !== launch) reached.current = { launch, upTo: 1 }
    const first = reached.current.upTo
    let alive = true
    const update = (edit: (base: Book) => Book) => {
      if (alive) setBook((last) => edit(last.launch === launch ? last : fresh(launch)))
    }
    invokeCommand(id, 'contents', { first }, { caller, baseUrl }).then(
      ({ value }) => {
        const lines = value as unknown as Line[]
        if (alive) reached.current = { launch, upTo: lines.at(-1)?.number ?? first }
        update((base) => ({
          ...base,
          lines: merged(base.lines, lines),
          filled: true,
          failure: null,
        }))
      },
      (error: unknown) => update((base) => ({ ...base, failure: commandFailure(error).message })),
    )
    return () => {
      alive = false
    }
    // ticket 不在函数里用：换了一格就有新的一行要补。
  }, [id, caller, baseUrl, ready, launch, ticket])

  const { lines: held } = here
  const lines = useMemo(() => [...held.values()].sort((a, b) => a.number - b.number), [held])
  return {
    lines,
    pending: ready && !here.filled,
    unsupported: live.view !== null && command === undefined,
    failure: here.failure,
  }
}
