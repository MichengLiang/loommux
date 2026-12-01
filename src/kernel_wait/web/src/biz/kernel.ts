/*
 * kernel 对象此刻的样子（kernel_wait/keeper/kernel.py 的 Kernel，与 keeper/state.py 的 Cell、Watch；字段的准确含义见 docs/reference/spec.rst 的
 * “kernel 对象”）。这里只写页面读到的那几样。
 */
import type { ObjectDescriptor } from '@hypermorph/state'

import { byGroup } from './group'
import type { Segment } from './segments'

export interface Cell {
  ticket: string
  /** In[n] 的 n：开始执行时由 IPython 给出；还在排队、或这是一眼时为 null。 */
  number: number | null
  source: string
  status: string
  error: string | null
  full_output: boolean
  /** kernel 打在消息头里的开始时刻（ISO 带时区）：还没有开始、或这一格没有执行时为空。 */
  started: string | null
  /** kernel 打在消息头里的结束时刻（ISO 带时区）；丢了时是守护者记下它丢了的那一刻。 */
  finished: string | null
}

/** 这一生的历史里的一格（keeper/state.py 的 Entry）：只有输入与完整输出，不记状态，也不记时刻。 */
export interface Entry {
  number: number
  /** 这一格的票号；认不出时为空（开机文件这类不经过守护者的格子）。 */
  ticket: string | null
  source: string
  /** 完整输出，一串分段；这一格还在跑、或进程死在这一格时为空。 */
  output: Segment[] | null
}

export interface Watch {
  status: string
  /** 一串分段，同最近一格的输出。 */
  output: Segment[]
  error: string | null
  ticket: string | null
  full_output: boolean
}

/** 目录里的 kernel，按组排：守护者与看板也住在同一个目录里，按类名认出 kernel。 */
export function kernelNames(directory: readonly ObjectDescriptor[]): string[] {
  return directory
    .flatMap((entry) =>
      entry.qualname === 'Kernel' && entry.object_id !== null ? [entry.object_id] : [],
    )
    .sort(byGroup)
}
