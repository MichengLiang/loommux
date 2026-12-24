/*
 * kernel 对象此刻的样子（字段的准确含义见 docs/reference/spec.rst 的“kernel 对象”）。形状由领域类生成（objects.generated.ts，
 * scripts/export_generated.py 写出、Python 的测试核对它没有过时），这里只给页面起用的名字：守护者改了字段，类型检查指出读错的地方。
 */
import type { ObjectDescriptor } from '@hypermorph/state'

import { byGroup } from './group'

/** 正在跑或刚跑完的一格（keeper/kernel_object/state.py 的 Cell）。 */
export type { Cell } from './objects.generated'
/** 这一生的历史里的一格（keeper/kernel_object/state.py 的 Entry）；输出是一串分段，这一格还在跑、或进程死在这一格时为空。 */
export type { Entry } from './objects.generated'
/** 目录里的一行（keeper/kernel_object/state.py 的 Line）：一格，不带输出。 */
export type { Line } from './objects.generated'
/** 一个监视（keeper/kernel_object/state.py 的 Watch）。 */
export type { Watch } from './objects.generated'

/** 同 contract/header.py 的 head：最近一格照槽位画，它那一行的代码由页面取，两处取的要是同一行。 */
export function firstLine(source: string): string {
  const lines = source
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
  return (/^%%loommux(\s|$)/.test(lines[0] ?? '') ? lines[1] : lines[0])?.slice(0, 120) ?? ''
}

/** 目录里的 kernel，按组排：守护者与看板也住在同一个目录里，按类名认出 kernel。 */
export function kernelIds(directory: readonly ObjectDescriptor[]): string[] {
  return directory
    .flatMap((entry) =>
      entry.qualname === 'Kernel' && entry.object_id !== null ? [entry.object_id] : [],
    )
    .sort(byGroup)
}
