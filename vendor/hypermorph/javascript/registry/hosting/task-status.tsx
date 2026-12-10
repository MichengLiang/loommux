import type { CommandView } from '@hypermorph/view'
import { Ban, CircleCheck, CircleSlash, CircleX, Clock, LoaderCircle, Unplug, type LucideIcon } from 'lucide-react'
import { CommandControl } from '../live/command-control'
import type { Live } from '../live/use-live'
import type { Ending, Phase } from './types'
import { type HostingLive, said, titleOf } from './use-hosting'
import type { Where } from './use-task'

/*
 * 看板与看一件共用的两个小件。
 *
 * 状态徽标是形状加字：一眼认得出的是记号，读得出的是字，颜色只用主题令牌（失败用 destructive），不靠颜色分状态。字从
 * 描述取：阶段与结局是 Phase、Ending 的 ValueTitles，排着的一件写 queued 字段的标题。
 *
 * 板上每一行的按钮是管家的一条命令带上这一行的参数（这一件的编号、这一组的名字）：交给 live 的 CommandControl 画成一个
 * 没有表单的按钮，不可用的原因、撤不回来先确认、被拒的原因都照 live 的做法，不另写一份。
 */

export type Status = 'queued' | Phase | Ending

const MARKS: Record<Status, LucideIcon> = {
  queued: Clock,
  flying: LoaderCircle,
  cancelling: CircleSlash,
  completed: CircleCheck,
  failed: CircleX,
  cancelled: Ban,
  interrupted: Unplug,
}

/** 一件此刻的状态：排着、阶段或结局；不在了的一件没有此刻，也就没有状态。 */
export function statusOf(task: { where: Where; phase: Phase | null; ending: Ending | null }): Status | null {
  if (task.where === 'gone') return null
  if (task.where === 'queued') return 'queued'
  return task.where === 'flying' ? (task.phase ?? 'flying') : (task.ending ?? 'interrupted')
}

export function TaskStatus({ hosting, status }: { hosting: HostingLive; status: Status }) {
  const Mark = MARKS[status]
  const text =
    status === 'queued'
      ? titleOf(hosting.intent, status)
      : status === 'flying' || status === 'cancelling'
        ? said(hosting.flight('phase'), status)
        : said(hosting.landed('ending'), status)
  return (
    <span data-status={status} className={`inline-flex shrink-0 items-center gap-1 text-sm ${status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
      {/* 飞行中的记号在转：在动的那几件一眼分得出；减弱动效的设置下不转。 */}
      <Mark aria-hidden="true" className={status === 'flying' ? 'size-4 motion-safe:animate-spin' : 'size-4'} />
      {text}
    </span>
  )
}

/** 一条命令带上这一行的参数，画成一个按钮。 */
export function BoundCommand({ command, live, values }: { command: CommandView; live: Live; values: Record<string, unknown> }) {
  const bound: CommandView = { ...command, kind: 'action', parameters: [] }
  const filled: Live = { ...live, invoke: (_, more = {}) => live.invoke(command, { ...values, ...more }) }
  return <CommandControl command={bound} live={filled} />
}
