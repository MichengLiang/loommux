/*
 * 看板上的一行（keeper/housekeeping/board.py 的 Row）。Kernel 列表、清理闲置、状态栏与详情页的页头读的都是这一份投影；行的形状由领域类
 * 生成（objects.generated.ts），看板加一个字段或改一个名，重写生成物，用到它的地方由类型检查指出来。
 *
 * 读的时候记着两件：touched 是 Python 的 ISO 带微秒，原样留着（回收时作为 seen 交回去，经 Date 往返就对不上了）；进程不在了的
 * 那一行，memory_mib 与 cpu_percent 是 null。
 */
import type { FieldView } from '@hypermorph/view'

import { useLive } from '@/components/live/use-live'

import type { Row } from './objects.generated'
import { fieldOf } from './view'

export type BoardRow = Row

/** 按号取行。get 交回 undefined 是常事：看板比目录晚一步，目录里刚出现的号这里可能还没有。 */
export type BoardRows = ReadonlyMap<string, BoardRow>

interface Board {
  /** kernels 字段，表格要它的标题与形状；看板还没到时，它与 rows 都是 undefined。 */
  field: FieldView | undefined
  rows: BoardRows | undefined
  /** 守护进程的哪一次启动。号只在一次启动里不重发：隔着重启，同一个号是另一台。 */
  runtime: string | null
}

export function useBoard(): Board {
  const { view, life } = useLive('board')
  const field = fieldOf(view, 'kernels')
  const value = field?.value as unknown as Record<string, BoardRow> | undefined
  return {
    field,
    rows: value === undefined ? undefined : new Map(Object.entries(value)),
    runtime: life?.runtime ?? null,
  }
}
