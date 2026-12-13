/*
 * 列表里勾着的几台一起回收（docs/explanation/pages.rst 的“Kernel 列表”）。按下先列出是哪几台；名单是按下那一刻的，收的就是
 * 看过的这几台。没有收的留在名单里，写着为什么，换成此刻的最后操作，再按一次才收。
 */
import { useEffect, useRef, useState } from 'react'

import type { BoardRows } from '@/biz/board'
import { Confirm } from '@/biz/confirm'
import { byGroup } from '@/biz/group'
import { Button } from '@/components/ui/button'
import { SelectionBar } from '@/shell/page-chrome'

import { CandidateItem } from './candidate-item'
import { type Candidate, candidateOf, countOf, useRecycling } from './use-recycling'
import type { Selection } from './use-selection'

/** 此刻看板上的这几台，连同它们的最后操作。 */
const listed = (ids: readonly string[], rows: BoardRows) =>
  [...ids].sort(byGroup).flatMap((id) => {
    const row = rows.get(id)
    return row === undefined ? [] : candidateOf(id, row.touched, rows)
  })

export function RecycleSelected({
  rows,
  selection: { chosen, going, clear },
  focusAfter,
}: {
  rows: BoardRows
  selection: Selection
  /** 选中条没有了，焦点交给谁。 */
  focusAfter: () => HTMLElement | null
}) {
  const [open, setOpen] = useState(false)
  const [asked, setAsked] = useState<readonly Candidate[]>([])
  const { outcomes, recycle, forget } = useRecycling()
  // 逐台收要一会儿，收完时要的是那一刻的看板。
  const board = useRef(rows)
  useEffect(() => {
    board.current = rows
  }, [rows])

  const confirm = async () => {
    const done = await recycle(asked)
    const refused = asked.filter(({ id }) => done.get(id) !== null).map(({ id }) => id)
    const left = listed(refused, board.current)
    if (left.length === 0) {
      clear()
      return null
    }
    setAsked(left)
    return `${left.length} 台没有收。`
  }

  return (
    <>
      <SelectionBar
        said={going.size > 0 ? `已选 ${going.size} 台` : null}
        onClear={() => {
          clear()
          focusAfter()?.focus()
        }}
      >
        <Button
          variant="destructive"
          size="sm"
          className="rounded-full"
          onClick={() => {
            forget()
            setAsked(listed(chosen, rows))
            setOpen(true)
          }}
        >
          回收…
        </Button>
      </SelectionBar>
      <Confirm
        title={`回收 ${countOf(asked)} 台 Kernel？`}
        action="回收"
        acting="正在回收…"
        open={open}
        onClose={() => setOpen(false)}
        onConfirm={confirm}
        className="data-[size=default]:sm:max-w-xl"
        finalFocus={() => (going.size > 0 ? true : focusAfter())}
      >
        <p>
          进程停下，变量、格子与它们起的进程都没有了，撤不回来。看到这份名单以后又有人用过的，不收。
        </p>
        <ul
          aria-label="要回收的 Kernel"
          className="text-foreground max-h-[40svh] divide-y overflow-y-auto rounded-lg border text-left"
        >
          {asked.map((candidate) => (
            <CandidateItem
              key={candidate.id}
              candidate={candidate}
              outcome={outcomes.get(candidate.id)}
            />
          ))}
        </ul>
      </Confirm>
    </>
  )
}
