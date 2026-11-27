/* 看板：一行一个 kernel，在干什么、占多少（内存与 CPU 是这一生的 cgroup 里全部进程的合计）。 */
import type { Shape } from '@hypermorph/view'

import { useLive } from '@/components/live/use-live'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

import { fieldOf, memberOf, said } from './view'

interface Row {
  status: string
  cell: string | null
  cell_status: string | null
  watching: number
  memory_mib: number | null
  cpu_percent: number | null
}

const HEADS = ['kernel', '状态', '最近一格', '在跑的监视', '内存', 'CPU'] as const

function cells(row: Row, shape: Shape | undefined): string[] {
  const cell =
    row.cell === null ? '—' : `${row.cell} ${said(memberOf(shape, 'cell_status'), row.cell_status)}`
  return [
    said(memberOf(shape, 'status'), row.status),
    cell,
    String(row.watching),
    row.memory_mib === null ? '—' : `${row.memory_mib} MiB`,
    row.cpu_percent === null ? '—' : `${row.cpu_percent.toFixed(1)}%`,
  ]
}

export function BoardTable() {
  const live = useLive('board')
  const kernels = fieldOf(live.view, 'kernels')
  const rows = Object.entries((kernels?.value ?? {}) as unknown as Record<string, Row>)
  if (kernels === undefined || rows.length === 0) return null
  return (
    <section aria-label={kernels.title ?? '看板'} className="space-y-2">
      <h2 className="text-muted-foreground text-sm">{kernels.title ?? '看板'}</h2>
      <Table>
        <TableHeader>
          <TableRow>
            {HEADS.map((head) => (
              <TableHead key={head}>{head}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(([name, row]) => (
            <TableRow key={name}>
              <TableCell className="font-mono">{name}</TableCell>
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
