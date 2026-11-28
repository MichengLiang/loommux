/*
 * 一个 kernel 的此刻：状态、按钮、最近一格（In [n]、代码、原文）、监视、最近一眼、环境的话。数据全部来自这个 kernel
 * 的活对象，与检查器看的是同一份状态。
 */
import { useLive } from '@/components/live/use-live'

import { CellBlock } from './cell-block'
import { Commands } from './commands'
import { Notices } from './notices'
import { fieldOf, said } from './view'
import { WatchList } from './watch-list'

const BUTTONS = ['interrupt', 'restart', 'recycle'] as const

/** descendants：这一组里的子 kernel 有几个，回收它时随之回收（docs/explanation/design.rst 的“一组 kernel”）。 */
export function KernelCard({ name, descendants }: { name: string; descendants: number }) {
  const live = useLive(name)
  const view = live.view
  const at = (field: string) => fieldOf(view, field)
  const status = at('status')
  const pid = at('pid')?.value
  const launch = at('launch')?.value
  const error = at('error')?.value
  return (
    <article aria-label={`kernel ${name}`} className="space-y-5 rounded-xl border p-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 className="font-mono text-lg font-semibold">{name}</h2>
          <p className="text-muted-foreground flex flex-wrap gap-x-4 text-sm">
            <span className="text-foreground">
              {status === undefined ? '正在连接' : said(status.shape, status.value)}
            </span>
            {typeof pid === 'number' ? <span>进程 {pid}</span> : null}
            {typeof launch === 'number' ? <span>第 {launch} 次拉起</span> : null}
          </p>
          {typeof error === 'string' ? (
            <p className="text-destructive text-sm wrap-anywhere">{error}</p>
          ) : null}
          {descendants === 0 ? null : (
            <p className="text-muted-foreground text-sm">
              回收会连同 {descendants} 个子 kernel 一起带走
            </p>
          )}
        </div>
        <Commands live={live} names={BUTTONS} />
      </header>
      <CellBlock slot={at('cell')} output={at('output')} />
      <WatchList field={at('watches')} />
      <CellBlock slot={at('glance')} output={at('glance_output')} glance />
      <Notices field={at('notices')} />
    </article>
  )
}
