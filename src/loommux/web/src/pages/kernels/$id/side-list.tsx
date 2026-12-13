/*
 * 左边那一列：上头选看哪一面，底下是“最新”，中间是这一面的各行。上下两头粘住，滚的只有中间。
 *
 * 格子旧的在上、新的在下，同笔记本的次序：新的一格接在末尾，已有的各行不挪（docs/explanation/pages.rst）。
 */
import { ArrowDownToLine } from 'lucide-react'
import { memo, useState } from 'react'

import { Choice } from '@/biz/choice'
import type { Line } from '@/biz/kernel'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { SplitList } from '@/shell/split'
import { replaceAddress } from '@/shell/use-hash-route'

import { addressOf, LATEST, type Place } from './place'
import { StatusMark } from './status-mark'
import { Took } from './took'
import type { Contents } from './use-contents'
import type { Kernel } from './use-kernel'

interface Props {
  kernel: Kernel
  contents: Contents
  place: Place
  agent: boolean
}

/** 三面里选一面。监视那一面先看第一个；一个都没有时也翻得过去，那里说没有。 */
export function Faces({ kernel: { id, watches }, place, agent }: Omit<Props, 'contents'>) {
  const names = Object.keys(watches)
  const first: Record<Place['face'], Place> = {
    cells: LATEST,
    watches: { face: 'watches', name: names[0] ?? '' },
    look: { face: 'look' },
  }
  return (
    <Choice
      label="看哪一面"
      value={place.face}
      options={[
        ['cells', '格子'],
        // 没有时也写 0：数字忽有忽无，右边那一个会跟着挪。
        ['watches', `监视 ${names.length}`],
        ['look', '看一眼'],
      ]}
      onChoose={(face) => replaceAddress(addressOf(id, first[face], agent))}
    />
  )
}

/** 几百行里每次只变一两行：没变的不重画。 */
const Row = memo(function Row({
  line,
  words,
  width,
}: {
  line: Line
  words: string
  width: number
}) {
  return (
    <span className="flex items-center gap-2">
      <span
        className="text-muted-foreground shrink-0 text-right tabular-nums"
        style={{ width: `${width}ch` }}
      >
        {line.number}
      </span>
      <StatusMark status={line.status} words={words} bare />
      <span className="min-w-0 flex-1 truncate font-mono">{line.head}</span>
      <span className="text-muted-foreground shrink-0 tabular-nums">
        <Took of={line} />
      </span>
    </span>
  )
})

const Say = ({ children }: { children: string }) => (
  <p className="text-muted-foreground px-3 py-2 text-sm">{children}</p>
)

function Cells({ kernel, contents, place, agent }: Props) {
  const { lines, last, pending, unsupported, failure, retry } = contents
  const current = place.face === 'cells' ? (place.number ?? last) : null
  if (unsupported) return <Say>守护进程还是旧的一版，重启以后才列得出格子</Say>
  if (pending || kernel.status === null) return <Skeleton className="h-28 w-full rounded-md" />
  return (
    <>
      {lines.length > 0 && (
        <Rows
          id={kernel.id}
          lines={lines}
          current={current}
          agent={agent}
          sayCell={kernel.sayCell}
        />
      )}
      {lines.length === 0 && failure === null && <Say>还没有格子</Say>}
      {failure !== null && (
        <div role="alert" className="space-y-2 px-3 py-2 text-sm">
          <p className="text-destructive-foreground wrap-anywhere">{`格子没有列全：${failure}`}</p>
          <Button variant="outline" size="sm" onClick={retry}>
            重试
          </Button>
        </div>
      )}
    </>
  )
}

/** 单独一个件：输出在刷时这一页一秒重画许多次，而各行没有变。 */
const Rows = memo(function Rows({
  id,
  lines,
  current,
  agent,
  sayCell,
}: {
  id: string
  lines: readonly Line[]
  current: number | null
  agent: boolean
  sayCell: Kernel['sayCell']
}) {
  const width = String(lines.at(-1)?.number).length
  return (
    <SplitList
      label="格子"
      current={String(current)}
      rows={lines.map((line) => ({
        id: String(line.number),
        href: addressOf(id, { face: 'cells', number: line.number }, agent),
        content: (
          <Row line={line} words={line.status === null ? '' : sayCell(line.status)} width={width} />
        ),
      }))}
    />
  )
})

function Watches({ kernel, place, agent }: Props) {
  const all = Object.entries(kernel.watches)
  if (all.length === 0) return <Say>没有监视</Say>
  return (
    <SplitList
      label="监视"
      current={place.face === 'watches' ? place.name : ''}
      rows={all.map(([name, watch]) => ({
        id: name,
        href: addressOf(kernel.id, { face: 'watches', name }, agent),
        content: (
          <span className="flex items-center gap-2">
            <StatusMark status={watch.status} words={kernel.sayWatch(watch.status)} bare />
            <span className="min-w-0 flex-1 truncate font-mono">{name}</span>
            <span className="text-muted-foreground shrink-0 tabular-nums">
              <Took of={watch} />
            </span>
          </span>
        ),
      }))}
    />
  )
}

/** 点了哪一格、停在那里以后，又来了几格。跟着最新的走时是 0。格子号每一生从头数，所以用它的地方按哪一生换新。 */
function useArrived(last: number | null, following: boolean): number {
  const [left, setLeft] = useState<number | null>(null)
  if (following && left !== null) setLeft(null)
  if (!following && left === null && last !== null) setLeft(last)
  return following || left === null || last === null ? 0 : Math.max(0, last - left)
}

/** 回到最新一格，接着跟。一直在原处：跟着的时候也写着。 */
export function Latest({
  kernel,
  contents,
  place,
  agent,
  className,
}: Props & { className?: string }) {
  const following = place.face === 'cells' && place.number === null
  const arrived = useArrived(contents.last, following)
  const words = arrived === 0 ? '回到最新' : `最新 · 又来了 ${arrived} 格`
  return (
    <Button
      variant="ghost"
      size="sm"
      aria-pressed={following}
      className={className}
      onClick={() => replaceAddress(addressOf(kernel.id, LATEST, agent))}
    >
      <ArrowDownToLine data-icon="inline-start" />
      {following ? '正跟着最新一格' : words}
    </Button>
  )
}

export function SideList(props: Props) {
  const { place } = props
  return (
    // 壳的那一栏上下各有 0.75rem 的内边距，粘住的位置从内边距里面算起，所以往外退同样多，行才不会从边上露出来。行滚进
    // 视野时让开上下两头（scroll-margin）。
    <div className="-my-3 flex min-h-[calc(100%+1.5rem)] flex-col [&_a]:scroll-my-14">
      <div className="bg-background sticky -top-3 z-10 py-2">
        <Faces {...props} />
      </div>
      <div className="flex-1">
        {place.face === 'cells' && <Cells {...props} />}
        {place.face === 'watches' && <Watches {...props} />}
        {place.face === 'look' && <Say>只有最近的一眼，看一眼不进历史</Say>}
      </div>
      <div className="bg-background sticky -bottom-3 z-10 py-2">
        <Latest key={props.kernel.era} {...props} className="w-full justify-start" />
      </div>
    </div>
  )
}
