/*
 * 看板：一行一个 kernel，在干什么、最后一次被操作是什么时候、占多少（内存与 CPU 是这一生的边界里全部进程的合计，Linux 上是它的 cgroup）。
 * 表按有没有人声明过在场分成两段（docs/explanation/recycling.rst 的“在场”）：有声明的一组多一栏在场，两组各有一条筛选栏；
 * 每行一个勾选框，选中与回收全页一份（recycle-bar.tsx）。默认按组排、按层缩进：孩子紧跟父 kernel；点表头能换一种看法，
 * 缩进不随排序走（它说的是归属，不是先后）。
 *
 * 排序与查找只是看的方式，不改变回收的依据：回收条拿到的是全部行（不是筛过、排过的这一份），勾选也不随查找清空。
 * 一行在哪一组、在场写什么，读的是行上这一家的数（看板按一家投影在场簿）：页面不另判。
 */
import type { Shape } from '@hypermorph/view'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { type ReactNode, useState } from 'react'

import { useLive } from '@/components/live/use-live'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

import { ago, moment, useNow } from './ago'
import { matches, word } from './find'
import { byGroup, depthOf } from './group'
import { type Presence, presenceText } from './presence'
import { ConditionBar, type Group, type Idleness, RecycleSelected, Results } from './recycle-bar'
import { useRecycle } from './recycle'
import { fieldOf, memberOf, said } from './view'

interface Row extends Idleness, Presence {
  cell: string | null
  cell_status: string | null
  watching: number
  memory_mib: number | null
  cpu_percent: number | null
}

// last_seen 为 null：这一家没人声明过在场，这一行在没声明的一组。
const groupOf = (row: Row): Group => (row.last_seen === null ? 'undeclared' : 'declared')

/** 两组的标题与一句说明：为什么这一组看这个时间。 */
const GROUPS: readonly (readonly [Group, string, string])[] = [
  ['declared', '有声明的一组', '使用者在踩“我还在”（按住或点一下）：看离开多久'],
  ['undeclared', '没声明的一组', '没有在场的信号：看最后操作'],
]

/** 能点着排的四列：kernel 是默认的按组（按号），其余三列按读数。 */
type By = 'kernel' | 'touched' | 'memory' | 'cpu'

/** 按哪一列、朝哪头。按组时 desc 没有意义，始终是 false。 */
interface Sort {
  by: By
  desc: boolean
}

/*
  列的宽度按内容定，不是让浏览器 auto 分。auto 分的结果是「在跑的监视」拿到 157px 去放一个
  「0」，而「最后操作」最长要写「2 小时 27 分钟前」。kernel 列不设宽，吃掉剩下的：号与描述同在这一格，描述是整张表里
  最长、也最要紧的字。号与描述各占一列时（初稿），正文只有 630px 上下，描述那一列剩不到 100px，几乎每条都截断。
  内存与 CPU 右对齐并用 tabular-nums：数字在跳（「43 MiB」到「1.2 GiB」位数不同），列不能跟着动。
*/
const HEADS = [
  { label: 'kernel', width: 'w-auto', by: 'kernel' },
  { label: '状态', width: 'w-[72px]' },
  { label: '最后操作', width: 'w-[128px]', by: 'touched' },
  { label: '最近一格', width: 'w-[116px]' },
  { label: '在跑的监视', width: 'w-[84px]' },
  { label: '内存', width: 'w-[88px]', align: 'text-right', by: 'memory' },
  { label: 'CPU', width: 'w-[76px]', align: 'text-right', by: 'cpu' },
] as const

/**
 * 表体那四列的列定义（「最近一格」起），与 cells() 给的四项同序。读数的对齐只写在列定义里，表体照着它读：原先表体另写
 * 一句 index >= 2 把「后两项右对齐」说了第二遍，同一件事两个坑，插一列就断。
 */
const READINGS = HEADS.slice(HEADS.findIndex((head) => head.label === '最近一格'))

/** 在场一栏插在最后操作后面：位置照列定义找，前面多一列时不跟着错位。 */
const BEFORE_PRESENCE = HEADS.findIndex((head) => head.label === '最后操作') + 1

/** 有声明的一组多的那一栏，排在最后操作后面：两个时间并排看，宽度与最后操作一样（最长同样是「2 小时 27 分钟前」）。 */
const PRESENCE_HEAD = { label: '在场', width: 'w-[128px]' } as const

type Sortable = Extract<(typeof HEADS)[number], { by: By }>

/*
  每一列点第一下时朝哪头：最该被看见的那一行最靠上。内存与 CPU 最多的在上（想知道谁最吃资源）；最后操作最久没动的
  在上（想知道谁最闲）。按组没有方向，组本身就是序。
*/
const DESCENDING: Record<By, boolean> = { kernel: false, touched: false, memory: true, cpu: true }

/** 一行在这一列上的读数：时刻按毫秒，内存与 CPU 就是读数本身；进程不在了的那一行两者都没有，是 null。 */
function reading(row: Row, by: Exclude<By, 'kernel'>): number | null {
  switch (by) {
    case 'touched':
      return Date.parse(row.touched)
    case 'memory':
      return row.memory_mib
    case 'cpu':
      return row.cpu_percent
  }
}

/**
 * 两行比大小。读数一样时按组，顺序不跟着观察的到达次序跳；没有读数的永远沉底——它不是一个 0，哪一头都不该把它当成
 * 最小（「—」不是「0 MiB」）。
 */
function compare(left: [string, Row], right: [string, Row], sort: Sort): number {
  if (sort.by === 'kernel') return byGroup(left[0], right[0])
  const a = reading(left[1], sort.by)
  const b = reading(right[1], sort.by)
  if (a === null || b === null) return a === b ? byGroup(left[0], right[0]) : a === null ? 1 : -1
  if (a === b) return byGroup(left[0], right[0])
  return (a < b ? -1 : 1) * (sort.desc ? -1 : 1)
}

/** 点一下这一列：同一列再点就反过来，换一列就进这一列的默认方向，点 kernel 回到按组。 */
function next(sort: Sort, by: By): Sort {
  if (by === 'kernel') return { by, desc: false }
  if (sort.by !== by) return { by, desc: DESCENDING[by] }
  return { by, desc: !sort.desc }
}

/** 勾上或取消：只增删一个号。勾选不随查找与排序变，所以不在这里清空。 */
function toggled(selected: ReadonlySet<string>, name: string, on: boolean): ReadonlySet<string> {
  const next = new Set(selected)
  if (on) next.add(name)
  else next.delete(name)
  return next
}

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

/** 四列的读数，顺序就是 READINGS 的顺序：最近一格、在跑的监视、内存、CPU。 */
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

/**
 * 能点着排的那几列：整格是一个按钮（键盘可达），aria-sort 把方向说给读屏，箭头说给眼睛；箭头 aria-hidden，列名仍是
 * 列名。勾选框那一列不参与排序。
 */
function SortHead({
  head,
  sort,
  onSort,
}: {
  head: Sortable
  sort: Sort
  onSort: (by: By) => void
}) {
  const active = sort.by === head.by
  const Arrow = sort.desc ? ArrowDown : ArrowUp
  return (
    <TableHead
      className={`${head.width} ${'align' in head ? head.align : ''}`}
      aria-sort={active ? (sort.desc ? 'descending' : 'ascending') : 'none'}
    >
      <button
        type="button"
        onClick={() => onSort(head.by)}
        className={`hover:text-foreground focus-visible:ring-ring/50 flex w-full items-center gap-1 rounded-sm outline-none focus-visible:ring-3 ${
          'align' in head && head.align === 'text-right' ? 'justify-end' : ''
        }`}
      >
        {head.label}
        {active ? <Arrow aria-hidden="true" className="size-3" /> : null}
      </button>
    </TableHead>
  )
}

/** 表体：一行一个 kernel，勾选框列在最前。勾选只在这里增删，不因为查找或排序被清掉。 */
function Rows({
  rows,
  shape,
  selected,
  now,
  present,
  onToggle,
}: {
  rows: readonly (readonly [string, Row])[]
  shape: Shape | undefined
  selected: ReadonlySet<string>
  now: number
  present: boolean
  onToggle: (name: string, on: boolean) => void
}) {
  return (
    <TableBody>
      {rows.map(([name, row]) => (
        <TableRow key={name} data-state={selected.has(name) ? 'selected' : undefined}>
          <TableCell>
            <Checkbox
              aria-label={`选中 ${name}`}
              checked={selected.has(name)}
              onCheckedChange={(on) => onToggle(name, on)}
            />
          </TableCell>
          <TableCell
            // 号在前、描述随后，一行放不下就截断，悬停给全文（卡片标题上写全）。缩进说归属：孩子比父 kernel 缩进一层，
            // 按别的列排时也不变。
            className="truncate"
            title={`${name} ${row.description}`}
            style={{ paddingLeft: `${0.5 + depthOf(name) * 1.25}rem` }}
          >
            <span className="font-mono tabular-nums">{name}</span>
            <span className="ml-2">{row.description}</span>
          </TableCell>
          <TableCell>
            <Status row={row} shape={shape} />
          </TableCell>
          <TableCell className="tabular-nums" title={moment(row.touched)}>
            {ago(row.touched, now)}
          </TableCell>
          {present ? (
            <TableCell
              className="tabular-nums"
              title={row.last_seen === null ? undefined : `最后见到 ${moment(row.last_seen)}`}
            >
              {presenceText(row, now) ?? '—'}
            </TableCell>
          ) : null}
          {cells(row, shape).map((text, index) => {
            const head = READINGS[index]
            return (
              <TableCell
                key={head.label}
                className={`tabular-nums ${'align' in head ? head.align : ''}`}
              >
                {text}
              </TableCell>
            )
          })}
        </TableRow>
      ))}
    </TableBody>
  )
}

/** 表头：勾选框那一列不参与排序；能点的几列由 SortHead 画，其余是平常的表头。present 时最后操作后面多一栏在场。 */
function HeadRow({
  sort,
  onSort,
  present,
}: {
  sort: Sort
  onSort: (by: By) => void
  present: boolean
}) {
  const heads = present
    ? [...HEADS.slice(0, BEFORE_PRESENCE), PRESENCE_HEAD, ...HEADS.slice(BEFORE_PRESENCE)]
    : HEADS
  return (
    <TableHeader>
      <TableRow>
        <TableHead className="w-8">
          <span className="sr-only">选中</span>
        </TableHead>
        {heads.map((head) =>
          'by' in head ? (
            <SortHead key={head.label} head={head} sort={sort} onSort={onSort} />
          ) : (
            <TableHead
              key={head.label}
              className={`${head.width} ${'align' in head ? head.align : ''}`}
            >
              {head.label}
            </TableHead>
          ),
        )}
      </TableRow>
    </TableHeader>
  )
}

interface Shared {
  shape: Shape | undefined
  sort: Sort
  onSort: (by: By) => void
  selected: ReadonlySet<string>
  onSelect: (names: ReadonlySet<string>) => void
  now: number
  needle: string
}

/** 一组：标题、为什么看这个时间、这一组的筛选栏，与这一组的表。空着时说一句，筛选栏仍在：策略可以先存下。 */
function GroupSection({
  group,
  title,
  hint,
  rows,
  shared,
}: {
  group: Group
  title: string
  hint: string
  rows: readonly (readonly [string, Row])[]
  shared: Shared
}) {
  const present = group === 'declared'
  let body: ReactNode
  if (rows.length > 0) {
    body = (
      <Table className="table-fixed">
        <HeadRow sort={shared.sort} onSort={shared.onSort} present={present} />
        <Rows
          rows={rows}
          shape={shared.shape}
          selected={shared.selected}
          now={shared.now}
          present={present}
          onToggle={(name, on) => shared.onSelect(toggled(shared.selected, name, on))}
        />
      </Table>
    )
  } else if (shared.needle !== '') {
    body = (
      <p className="text-muted-foreground text-sm">
        这一组没有号或描述里带 {shared.needle} 的 kernel
      </p>
    )
  } else {
    body = (
      <p className="text-muted-foreground text-sm">
        {present
          ? '还没有 kernel 声明过在场：按住（loommux attend）或点一下（presence heartbeat）以后出现在这里'
          : '没有'}
      </p>
    )
  }
  return (
    <section aria-label={title} className="space-y-2">
      <h3 className="text-sm font-medium">
        {title}
        <span className="text-muted-foreground ml-2 font-normal">{hint}</span>
      </h3>
      <ConditionBar group={group} onSelect={shared.onSelect} />
      {body}
    </section>
  )
}

export function BoardTable({
  query,
  onQuery,
}: {
  query: string
  onQuery: (query: string) => void
}) {
  const live = useLive('board')
  const now = useNow()
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set())
  const [sort, setSort] = useState<Sort>({ by: 'kernel', desc: false })
  const recycling = useRecycle()
  const kernels = fieldOf(live.view, 'kernels')
  const all = Object.entries((kernels?.value ?? {}) as unknown as Record<string, Row>).sort(
    ([left], [right]) => byGroup(left, right),
  )
  if (kernels === undefined) return null
  // 一行都没有时不画表；刚收掉的是最后一台时，这一次回收的结果仍要看得见。
  if (all.length === 0)
    return recycling.results.length === 0 ? null : (
      <section aria-label={kernels.title ?? '看板'}>
        <Results results={recycling.results} />
      </section>
    )
  const needle = word(query)
  /*
    排序只作用于这张表：表是拿来看的读数，顺序就是意思。卡片不跟着排——一张卡片是一块“此刻”的块，谁上谁下不表达优先级，
    所以它们按目录序（pages/kernels/page.tsx）。缩进也不随排序走：它说的是归属（谁是谁的孩子），不是先后。
  */
  const rows = all
    .filter(([name, row]) => matches(name, row.description, query))
    .sort((left, right) => compare(left, right, sort))
  const shared: Shared = {
    shape: kernels.shape,
    sort,
    onSort: (by) => setSort(next(sort, by)),
    selected,
    onSelect: setSelected,
    now,
    needle,
  }
  return (
    <section aria-label={kernels.title ?? '看板'} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-muted-foreground flex items-baseline gap-2 text-sm">
          {kernels.title ?? '看板'}
          {needle === '' ? null : (
            <span className="tabular-nums">
              {rows.length} / {all.length}
            </span>
          )}
        </h2>
        <Input
          aria-label="按号与描述找"
          placeholder="按号与描述找"
          value={query}
          onChange={(event) => onQuery(event.target.value)}
          className="h-8 w-44"
        />
      </div>
      {/*
        回收条拿到的是全部行，不是屏幕上这一份：收一个 kernel 会带走整组，确认框里要能说出此刻不在屏幕上的孩子；勾选也
        不随查找清空。屏幕上的过滤与排序不改变回收的依据。
      */}
      <RecycleSelected
        rows={all}
        selected={selected}
        onSelect={setSelected}
        recycling={recycling}
      />
      {GROUPS.map(([group, title, hint]) => (
        <GroupSection
          key={group}
          group={group}
          title={title}
          hint={hint}
          rows={rows.filter(([, row]) => groupOf(row) === group)}
          shared={shared}
        />
      ))}
    </section>
  )
}
