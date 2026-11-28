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

/*
  列的宽度按内容定，不是让浏览器 auto 分。auto 分的结果是「在跑的监视」拿到 157px 去放一个
  「0」，而「最后操作」最长要写「2 小时 27 分钟前」。名字列不设宽，吃掉剩下的。
  内存与 CPU 右对齐并用 tabular-nums：数字在跳（「43 MiB」到「1.2 GiB」位数不同），列不能跟着动。
*/
const HEADS = [
  { label: 'kernel', width: 'w-auto' },
  { label: '状态', width: 'w-[72px]' },
  { label: '最后操作', width: 'w-[128px]' },
  { label: '最近一格', width: 'w-[116px]' },
  { label: '在跑的监视', width: 'w-[84px]' },
  { label: '内存', width: 'w-[88px]', align: 'text-right' },
  { label: 'CPU', width: 'w-[76px]', align: 'text-right' },
] as const

/** 状态：执行中加点、用前景色；空闲退到次要色；其余（启动中、回收中、已退出）留着前景色。 */
function Status({ row, shape }: { row: Row; shape: Shape | undefined }) {
  const text = said(memberOf(shape, 'status'), row.status)
  if (row.status === 'busy') {
    return (
      <span className="flex items-center gap-1.5">
        <span aria-hidden="true" className="bg-foreground size-1.5 shrink-0 rounded-full" />
        {text}
      </span>
    )
  }
  return <span className={row.status === 'idle' ? 'text-muted-foreground' : undefined}>{text}</span>
}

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
      <Table className="table-fixed">
        <TableHeader>
          <TableRow>
            <TableHead className="w-8">
              <span className="sr-only">选中</span>
            </TableHead>
            {HEADS.map((head) => (
              <TableHead
                key={head.label}
                className={`${head.width} ${'align' in head ? head.align : ''}`}
              >
                {head.label}
              </TableHead>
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
              <TableCell>
                <Status row={row} shape={kernels.shape} />
              </TableCell>
              <TableCell className="tabular-nums" title={moment(row.touched)}>
                {ago(row.touched, now)}
              </TableCell>
              {cells(row, kernels.shape).map((text, index) => (
                <TableCell
                  key={index}
                  className={index >= 2 ? 'text-right tabular-nums' : 'tabular-nums'}
                >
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
