/* 列表另外两面的右边：一个监视的输出；最近一眼的代码与输出。 */
import type { Line } from '@/biz/kernel'
import { segmentsOf } from '@/biz/segments'
import { replaceOnClick } from '@/shell/use-hash-route'

import { Card } from './card'
import { CellView } from './cell-view'
import { CopyOutput, Original } from './output'
import { addressOf } from './place'
import { StatusMark } from './status-mark'
import { Took } from './took'
import { isRunning, type Kernel } from './use-kernel'

const Empty = ({ children }: { children: string }) => (
  <p className="text-muted-foreground flex-1 text-sm">{children}</p>
)

/** 是哪一格登记的；那一格在这一生里认得出时，点过去看它。 */
function RegisteredBy({
  id,
  ticket,
  lines,
}: {
  id: string
  ticket: string | null
  lines: readonly Line[]
}) {
  const line = ticket === null ? undefined : lines.find((each) => each.ticket === ticket)
  if (line === undefined) return null
  return (
    <a
      href={addressOf(id, { face: 'cells', number: line.number }, false)}
      onClick={replaceOnClick}
      className="text-muted-foreground underline underline-offset-4"
    >
      {`In [${line.number}] 登记`}
    </a>
  )
}

export function WatchPane({
  kernel,
  name,
  lines,
}: {
  kernel: Kernel
  name: string
  lines: readonly Line[]
}) {
  const watch = Object.hasOwn(kernel.watches, name) ? kernel.watches[name] : undefined
  if (watch === undefined)
    return (
      <Empty>
        {name === '' ? '没有监视' : `没有叫 ${name} 的监视：它结束以后，再交一格就退场了`}
      </Empty>
    )
  const running = isRunning(watch.status)
  const parts = segmentsOf(watch.output)
  return (
    <section key={name} aria-label={`监视 ${name}`} className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex h-7 shrink-0 items-center gap-4 text-sm">
        <h2 className="min-w-0 truncate font-mono text-base font-semibold">{name}</h2>
        <StatusMark status={watch.status} words={kernel.sayWatch(watch.status)} />
        <span className="text-muted-foreground shrink-0 tabular-nums">
          <Took of={watch} />
        </span>
        <RegisteredBy id={kernel.id} ticket={watch.ticket} lines={lines} />
        {watch.error !== null && (
          <span className="text-destructive-foreground min-w-0 truncate" title={watch.error}>
            {watch.error}
          </span>
        )}
      </div>
      <Card title="输出" fill aside={<CopyOutput parts={parts} />}>
        <Original parts={parts} running={running} empty={running ? '还没有写出内容' : '没有输出'} />
      </Card>
    </section>
  )
}

export function GlancePane({ kernel: { glance, sayCell } }: { kernel: Kernel }) {
  if (glance === null) return <Empty>还没有看过一眼</Empty>
  return (
    <CellView
      key={glance.ticket}
      heading="看一眼"
      cell={glance}
      words={glance.status === null ? '' : sayCell(glance.status)}
      page={null}
    />
  )
}
