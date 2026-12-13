/*
 * 右边正在看的那一格。要看的那一格（连同 Agent 读到的那一页）没到齐之前，屏幕上仍是原来那一格，到了整块换掉：快的时候只有几十
 * 毫秒，中间换成一句“正在取”，那一句本身就是一闪。
 */
import { useMemo, useState } from 'react'

import { Choice } from '@/biz/choice'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { replaceAddress, replaceOnClick } from '@/shell/use-hash-route'

import { CellView } from './cell-view'
import { addressOf, LATEST, type Place } from './place'
import { type AgentPage, useAgentPage } from './use-agent-page'
import { useEntry } from './use-entry'
import { isRunning, type Kernel, type Shown } from './use-kernel'

type Drawn =
  | { kind: 'cell'; cell: Shown; page: AgentPage | null }
  | { kind: 'missing'; number: number }
  | { kind: 'failed'; number: number; message: string }

/** 要看的那一格：在槽位上的读活对象，其余按号去取。stamp 变了，Agent 读到的那一页就要重取。 */
function useCell({ id, era, slot }: Kernel, number: number | null, last: number | null) {
  const inSlot = slot?.number === number ? slot : null
  const { got, retry } = useEntry(id, era, inSlot === null ? number : null, last)
  if (inSlot !== null) {
    const running = isRunning(inSlot.status)
    return { cell: inSlot, missed: null, retry, growth: { stamp: String(inSlot.status), running } }
  }
  const growth = { stamp: 'covered', running: false }
  if (got?.kind === 'entry') return { cell: got.entry, missed: null, retry, growth }
  return { cell: null, missed: got, retry, growth }
}

/** 连同 Agent 读到的那一页；没到齐时 target 是 null。 */
function useTarget(kernel: Kernel, number: number | null, last: number | null, agent: boolean) {
  const { cell, missed, retry, growth } = useCell(kernel, number, last)
  // 排着队的还没有号，也就没有那一页：先画原文。
  const asked = agent && cell !== null ? cell.number : null
  const page = useAgentPage(kernel.id, asked, growth)
  const waiting = asked !== null && page === null
  const target = useMemo<Drawn | null>(() => {
    if (cell !== null) return waiting ? null : { kind: 'cell', cell, page }
    return number === null || missed === null ? null : { ...missed, number }
  }, [cell, page, waiting, missed, number])
  return { target, retry }
}

/** 此刻画什么；还什么都画不出来时 drawn 是 null。 */
function useDrawn(kernel: Kernel, number: number | null, last: number | null, agent: boolean) {
  const { target, retry } = useTarget(kernel, number, last, agent)
  const [held, setHeld] = useState(target)
  if (target !== null && target !== held) setHeld(target)
  return { drawn: target ?? held, busy: target === null, retry }
}

export function CellPane({
  kernel,
  place,
  last,
  agent,
}: {
  kernel: Kernel
  place: Extract<Place, { face: 'cells' }>
  /** 这一生的最后一格（use-contents.ts 的 last）。 */
  last: number | null
  agent: boolean
}) {
  const { id, slot, sayCell } = kernel
  const number = place.number ?? (slot === null ? last : slot.number)
  const { drawn, busy, retry } = useDrawn(kernel, number, last, agent)
  if (drawn === null)
    return <Skeleton className="min-h-64 w-full flex-1 rounded-xl" aria-label="正在取" />
  if (drawn.kind === 'missing')
    return (
      <p className="text-muted-foreground flex-1 text-sm">
        {`这一生没有第 ${drawn.number} 格：它可能属于重启以前。`}
        <a
          href={addressOf(id, LATEST, agent)}
          onClick={replaceOnClick}
          className="text-foreground ml-2 underline underline-offset-4"
        >
          看最新一格
        </a>
      </p>
    )
  if (drawn.kind === 'failed')
    return (
      <div role="alert" className="flex flex-1 items-start gap-3 text-sm">
        <span className="text-destructive-foreground">{`第 ${drawn.number} 格没有取到：${drawn.message}`}</span>
        <Button variant="outline" size="sm" onClick={retry}>
          重试
        </Button>
      </div>
    )
  const { cell, page } = drawn
  return (
    <CellView
      // 换一格从头读：滚到哪里、展开了几段，都不带过去。认票号：排队的还没有格子号，开始执行以后仍是它。
      key={cell.ticket ?? cell.number}
      heading={`In [${cell.number ?? ' '}]`}
      cell={cell}
      words={cell.status === null ? '' : sayCell(cell.status)}
      page={page}
      busy={busy}
      choice={
        <Choice
          label="看哪一种输出"
          value={agent ? 'agent' : 'original'}
          options={[
            ['original', '原文'],
            ['agent', 'Agent 读到的'],
          ]}
          onChoose={(view) => replaceAddress(addressOf(id, place, view === 'agent'))}
        />
      }
    />
  )
}
