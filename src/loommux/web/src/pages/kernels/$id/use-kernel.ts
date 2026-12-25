/*
 * 这台 kernel 此刻的样子：活对象上这一页要的几样。槽位上的格子属于哪一生，看状态就知道：新一生就绪时守护者清空槽位
 * （loommux#011），所以只有在重启中、或重启没能起来时，挂着的才是上一生的格子，这时当作没有。进程自己退出时，槽位上那一格
 * 与留下的历史同属一生。
 */
import type { CommandView, Shape } from '@hypermorph/view'
import { useCallback, useMemo } from 'react'

import { type Live, useLive } from '@/components/live/use-live'
import type { Cell, Watch } from '@/biz/kernel'
import type { CellStatus, KernelState } from '@/biz/objects.generated'
import { type Segment, segmentsOf } from '@/biz/segments'
import { fieldOf, memberOf, said } from '@/biz/view'

/** 画得出来的一格：取自槽位、历史或最近一眼，都是这一个样子。 */
export interface Shown {
  /** 还没开始执行的一格、一眼没有号。 */
  number: number | null
  /** 一格里再执行的一格没有票。 */
  ticket: string | null
  status: CellStatus | null
  error: string | null
  started: string | null
  finished: string | null
  /** 中间电脑睡着的秒数；认不出票的一格为空。 */
  asleep: number | null
  source: string
  /** null：历史里还没有写下。 */
  output: Segment[] | null
}

export interface Kernel {
  id: string
  live: Live
  status: string | null
  /** 哪一生：重启换一生；守护进程重启以后号从头发，同一个号、同样是第一次拉起的，也可能是另一台。 */
  era: string | null
  /** 进程为什么没能启动，或为什么不在了。 */
  error: string | null
  /** 槽位上这一生的那一格。 */
  slot: Shown | null
  glance: Shown | null
  watches: Readonly<Record<string, Watch>>
  /** 一格、一个监视的状态在声明处的说法。 */
  sayCell: (status: string) => string
  sayWatch: (status: string) => string
  sayStatus: string
}

type View = Live['view']

const BETWEEN_LIVES = new Set(['restarting', 'failed'])
const NO_WATCHES: Readonly<Record<string, Watch>> = {}

const valueOf = (view: View, name: string) => fieldOf(view, name)?.value
const shapeOf = (view: View, name: string) => fieldOf(view, name)?.shape

const textOf = (value: unknown) => (typeof value === 'string' ? value : null)

const eraOf = ({ view, life }: Live) =>
  view === null || life === null
    ? null
    : [life.runtime, life.order, valueOf(view, 'launch') as KernelState['launch']].join('/')

/** 一个槽位与它的输出；hidden 时挂着的不是这一生的。 */
function useShown(view: View, [cell, output]: [string, string], hidden: boolean): Shown | null {
  const at = valueOf(view, cell)
  const written = valueOf(view, output)
  return useMemo(
    () => (hidden || !at ? null : { ...(at as unknown as Cell), output: segmentsOf(written) }),
    [hidden, at, written],
  )
}

/** 说法取自形状，形状不随状态变：同一个函数一直交下去，收它的件才认得出什么都没变。 */
function useSpeaker(shape: Shape | undefined) {
  return useCallback((status: string) => said(memberOf(shape, 'status'), status), [shape])
}

export function useKernel(id: string): Kernel {
  const live = useLive(id)
  const { view } = live
  const status = textOf(valueOf(view, 'status'))
  const previousLife = status !== null && BETWEEN_LIVES.has(status)
  return {
    id,
    live,
    status,
    era: eraOf(live),
    error: textOf(valueOf(view, 'error')),
    slot: useShown(view, ['cell', 'output'], previousLife),
    glance: useShown(view, ['glance', 'glance_output'], previousLife),
    watches: (valueOf(view, 'watches') ?? NO_WATCHES) as unknown as Kernel['watches'],
    sayCell: useSpeaker(shapeOf(view, 'cell')),
    sayWatch: useSpeaker(shapeOf(view, 'watches')),
    sayStatus: status === null ? '正在连接' : said(shapeOf(view, 'status'), status),
  }
}

/** 这台 kernel 上的一条命令；还没连上、守护进程太旧时没有。 */
export const commandOf = ({ view }: Live, name: string): CommandView | undefined =>
  view?.commands.find((command) => command.name === name)

/** 还没跑完的两种。 */
export const isRunning = (status: string | null) => status === 'queued' || status === 'running'
