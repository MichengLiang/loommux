/*
 * kernel 对象此刻的样子（kernel_wait/kernel.py 的 Kernel 与 Cell、Watch；字段的准确含义见 docs/reference/spec.rst 的
 * “kernel 对象”）。这里只写页面读到的那几样。
 */
import type { ObjectDescriptor } from '@hypermorph/state'

import { byGroup } from './group'

export interface Cell {
  ticket: string
  /** In[n] 的 n：开始执行时由 IPython 给出；还在排队、或这是一眼时为 null。 */
  number: number | null
  source: string
  status: string
  error: string | null
  full_output: boolean
}

export interface Watch {
  status: string
  output: string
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
