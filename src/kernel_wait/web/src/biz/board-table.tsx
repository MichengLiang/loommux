/*
 * 看板：一行一个 kernel，在干什么、最后一次被操作是什么时候、占多少（内存与 CPU 是这一生的 cgroup 里全部进程的合计）。
 * 每行一个勾选框，批量回收在表上方（recycle-bar.tsx）。按组排、按层缩进：孩子紧跟在父 kernel 下面。
 */
import type { Shape } from '@hypermorph/view'
import { useState } from 'react'

import { useLive } from '@/components/live/use-live'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

import { ago, moment, useNow } from './ago'
import { byGroup, depthOf } from './group'
import { type Idleness, RecycleBar } from './recycle-bar'
import { fieldOf, memberOf, said } from './view'

interface Row extends Idleness {
  cell: string | null
  cell_status: string | null
  watching: number
  memory_mib: number | null
  cpu_percent: number | null
}

const HEADS = ['kernel', '状态', '最后操作', '最近一格', '在跑的监视', '内存', 'CPU'] as const

function cells(row: Row, shape: Shape | undefined): string[] {
  const cell =
    row.cell === null ? '—' : `${row.cell} ${said(memberOf(shape, 'cell_status'), row.cell_status)}`
  return [
    cell,
    String(row.watching),
    row.memory_mib === null ? '—' : `${row.memory_mib} MiB`,
    row.cpu_percent === null ? '—' : `${row.cpu_percent.toFixed(1)}%`,
  ]
}

export function BoardTable() {
  const live = useLive('board')
  const now = useNow()
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set())
  const kernels = fieldOf(live.view, 'kernels')
  const rows = Object.entries((kernels?.value ?? {}) as unknown as Record<string, Row>).sort(
    ([left], [right]) => byGroup(left, right),
  )
  if (kernels === undefined || rows.length === 0) return null
  const toggle = (name: string, on: boolean) => {
    const next = new Set(selected)
    if (on) next.add(name)
    else next.delete(name)
    setSelected(next)
  }
  return (
    <section aria-label={kernels.title ?? '看板'} className="space-y-3">
      <h2 className="text-muted-foreground text-sm">{kernels.title ?? '看板'}</h2>
      <RecycleBar rows={rows} selected={selected} onSelect={setSelected} />
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-8">
              <span className="sr-only">选中</span>
            </TableHead>
            {HEADS.map((head) => (
              <TableHead key={head}>{head}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(([name, row]) => (
            <TableRow key={name} data-state={selected.has(name) ? 'selected' : undefined}>
              <TableCell>
                <Checkbox
                  aria-label={`选中 ${name}`}
                  checked={selected.has(name)}
                  onCheckedChange={(on) => toggle(name, on)}
                />
              </TableCell>
              <TableCell
                className="font-mono"
                style={{ paddingLeft: `${0.5 + depthOf(name) * 1.25}rem` }}
              >
                {name}
              </TableCell>
              <TableCell>{said(memberOf(kernels.shape, 'status'), row.status)}</TableCell>
              <TableCell className="tabular-nums" title={moment(row.touched)}>
                {ago(row.touched, now)}
              </TableCell>
              {cells(row, kernels.shape).map((text, index) => (
                <TableCell key={index} className="tabular-nums">
                  {text}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </section>
  )
}
