/*
 * kernel 对象此刻的样子（loommux/keeper/kernel.py 的 Kernel，与 keeper/state.py 的 Cell、Watch；字段的准确含义见 docs/reference/spec.rst 的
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

/** 这一生的历史里的一格（keeper/state.py 的 Entry）。 */
export interface Entry {
  number: number
  /** 这一格的票号；认不出时为空（一格里再执行的一格，不经过守护者），状态、时刻这几样随之为空。 */
  ticket: string | null
  status: string | null
  error: string | null
  full_output: boolean | null
  started: string | null
  finished: string | null
  notices: string[] | null
  source: string
  /** 完整输出，一串分段；这一格还在跑、或进程死在这一格时为空。 */
  output: Segment[] | null
}

/** 目录里的一行（keeper/state.py 的 Line）：一格，不带输出。 */
export interface Line {
  number: number
  ticket: string | null
  status: string | null
  started: string | null
  finished: string | null
  /** 代码里格子头以后第一行有字的。 */
  head: string
}

/** 同 contract/header.py 的 head：最近一格照槽位画，它那一行的代码由页面取，两处取的要是同一行。 */
export function firstLine(source: string): string {
  const lines = source
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
  return (/^%%loommux(\s|$)/.test(lines[0] ?? '') ? lines[1] : lines[0])?.slice(0, 120) ?? ''
}

export interface Watch {
  status: string
  /** 一串分段，同最近一格的输出。 */
  output: Segment[]
  error: string | null
  ticket: string | null
  full_output: boolean
  started: string | null
  finished: string | null
}

/** 目录里的 kernel，按组排：守护者与看板也住在同一个目录里，按类名认出 kernel。 */
export function kernelIds(directory: readonly ObjectDescriptor[]): string[] {
  return directory
    .flatMap((entry) =>
      entry.qualname === 'Kernel' && entry.object_id !== null ? [entry.object_id] : [],
    )
    .sort(byGroup)
}
