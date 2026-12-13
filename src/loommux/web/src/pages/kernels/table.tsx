/*
 * 一张表，一行一台（docs/explanation/pages.rst 的“Kernel 列表”）。Kernel 一列拿剩下的全部宽度：描述是认出一台的依据。
 * 放不下六列时只留 Kernel 与状态，其余几样写在描述下面。
 */
import type { Shape } from '@hypermorph/view'
import { cn } from 'cn'
import { ArrowDown, ArrowUp } from 'lucide-react'
import type { ReactNode } from 'react'

import { ago, moment, useNow } from '@/biz/ago'
import { depthOf } from '@/biz/group'
import { KernelStatus } from '@/biz/kernel-status'
import { session, sessionText } from '@/biz/presence'
import { memberOf, said } from '@/biz/view'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

import { addressOf, LATEST } from './$id/place'
import type { By, Entry, Sort } from './order'

/** 宽得下时才有的几列。 */
const WIDE = 'hidden @4xl:table-cell'

type Head = {
  label: string
  /** 按最长的那句话留宽：数字在跳，列不动。 */
  className: string
  /** 能点着排的；null 是回到按组。 */
  by?: By | null
  /** 数字靠右。 */
  end?: boolean
}

const HEADS: readonly Head[] = [
  { label: 'Kernel', className: '', by: null },
  { label: '状态', className: 'w-20 @4xl:w-38' },
  { label: '最后操作', className: cn('w-36', WIDE), by: 'touched' },
  { label: '会话', className: cn('w-40', WIDE) },
  { label: '内存', className: cn('w-24', WIDE), by: 'memory', end: true },
  { label: 'CPU', className: cn('w-20', WIDE), by: 'cpu', end: true },
]

function directionOf(by: By | null | undefined, sort: Sort | null) {
  if (by === undefined) return undefined
  if (by !== (sort?.by ?? null)) return 'none'
  return sort?.desc ? 'descending' : 'ascending'
}

function HeadCell({
  head: { label, className, by, end },
  sort,
  onSort,
}: {
  head: Head
  sort: Sort | null
  onSort: (by: By | null) => void
}) {
  const direction = directionOf(by, sort)
  const Arrow = direction === 'descending' ? ArrowDown : ArrowUp
  return (
    <TableHead className={cn(className, end && 'text-right')} aria-sort={direction}>
      {by === undefined ? (
        label
      ) : (
        <button
          type="button"
          onClick={() => onSort(by)}
          className={cn(
            'hover:bg-press -mx-1.5 inline-flex h-7 items-center gap-1 rounded-md px-1.5 transition-colors',
            // 箭头在列名左边，列名才与下面的数对齐。
            end && 'flex-row-reverse',
          )}
        >
          {label}
          {/* 按组是缺省的排法，不画箭头；位置留着，点了列名不挪。 */}
          <Arrow
            aria-hidden="true"
            className={cn('size-3.5', (by === null || direction === 'none') && 'invisible')}
          />
        </button>
      )}
    </TableHead>
  )
}

const mib = (value: number | null) => (value === null ? '—' : `${value} MiB`)
const percent = (value: number | null) => (value === null ? '—' : `${value.toFixed(1)}%`)

/** 点一行的任何地方都进去。在行里拖着选字，松手时也算一次点击，这时留在原地。 */
function enter(address: string) {
  if (window.getSelection()?.type === 'Range') return
  window.location.hash = address
}

function Row({
  entry: [id, row],
  shape,
  now,
  grouped,
}: {
  entry: Entry
  shape: Shape | undefined
  now: number
  grouped: boolean
}) {
  const address = addressOf(id, LATEST, false)
  const touched = ago(row.touched, now)
  const watching = row.watching > 0 && `${row.watching} 个监视`
  return (
    <TableRow className="cursor-pointer" onClick={() => enter(address)}>
      {/* 缩进说的是上一行的孩子，换了排法，上一行就不是父 kernel 了。 */}
      <TableCell
        className="py-2.5"
        style={{ paddingLeft: `${0.5 + (grouped ? depthOf(id) : 0) * 1.5}rem` }}
      >
        <a
          href={address}
          title={row.description}
          // 链接自己会去；再传给整行，按住 Ctrl 在新标签页打开时，这一页也跟着走了。
          onClick={(event) => event.stopPropagation()}
          className="block min-h-6 truncate leading-6 underline-offset-4 hover:underline"
        >
          <span className="text-muted-foreground mr-1 font-mono tabular-nums">{id}</span>{' '}
          {row.description}
        </a>
        <div className="text-muted-foreground truncate tabular-nums @4xl:hidden">
          {[touched, sessionText(row, now), mib(row.memory_mib), watching]
            .filter(Boolean)
            .join(' · ')}
        </div>
      </TableCell>
      <TableCell className="tabular-nums">
        <KernelStatus status={row.status}>
          {said(memberOf(shape, 'status'), row.status)}
        </KernelStatus>
        {watching && (
          <span className="text-muted-foreground hidden @4xl:inline">{` · ${watching}`}</span>
        )}
      </TableCell>
      <TableCell className={cn('tabular-nums', WIDE)} title={moment(row.touched)}>
        {touched}
      </TableCell>
      <TableCell
        className={cn('text-muted-foreground tabular-nums', WIDE)}
        title={row.last_seen === null ? undefined : `最后见到 ${moment(row.last_seen)}`}
      >
        {session(row, now)}
      </TableCell>
      <TableCell className={cn('text-right tabular-nums', WIDE)}>{mib(row.memory_mib)}</TableCell>
      <TableCell className={cn('text-right tabular-nums', WIDE)}>
        {percent(row.cpu_percent)}
      </TableCell>
    </TableRow>
  )
}

export function KernelTable({
  entries,
  shape,
  sort,
  onSort,
  empty,
}: {
  entries: readonly Entry[]
  /** 看板一行的形状，状态的说法取自它。 */
  shape: Shape | undefined
  sort: Sort | null
  onSort: (by: By | null) => void
  empty: ReactNode
}) {
  const now = useNow()
  return (
    <div className="@container">
      <Table className="table-fixed">
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            {HEADS.map((head) => (
              <HeadCell key={head.label} head={head} sort={sort} onSort={onSort} />
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {entries.map((entry) => (
            <Row key={entry[0]} entry={entry} shape={shape} now={now} grouped={sort === null} />
          ))}
        </TableBody>
      </Table>
      {entries.length === 0 && (
        <div className="text-muted-foreground flex items-center justify-center gap-3 py-16 text-sm">
          {empty}
        </div>
      )}
    </div>
  )
}
