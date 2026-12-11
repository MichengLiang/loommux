/*
 * 回收一个 kernel，带上回收的人看到的最后操作（docs/explanation/recycling.rst 的“最后操作与回收”）：看到以后有人用过它，
 * kernel 在锁里核对、拒绝，这里交回它的原话。批量回收（recycle-bar.tsx）与 kernel 卡片（recycle-button.tsx）走这同一条路。
 *
 * seen 原样传状态里收到的字符串：Python 的 ISO 带微秒，经 Date 往返只剩毫秒，就对不上了。
 */
import { invokeCommand } from '@hypermorph/state'
import { useState } from 'react'

import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'

export interface Where {
  caller: string | null
  baseUrl: string
}

/** 收了交回 null；被拒（在你看到以后又被操作过、已经在回收……）交回拒绝的原话。 */
export async function recycleSeen(
  kernel: string,
  seen: string,
  where: Where,
): Promise<string | null> {
  try {
    await invokeCommand(kernel, 'recycle', { seen }, where)
    return null
  } catch (error) {
    return commandFailure(error).message
  }
}

export interface Result {
  kernel: string
  text: string
}

/**
 * 逐个回收选中的：各自的结果各自报，一个被拒不拦着下一个。
 *
 * 由看板（board-table.tsx）持有，不放在回收条里：收掉最后一台以后看板没有行，回收条随之不画，状态若在它身上，结果
 * 就跟着丢了。看板本身一直挂着，结果留到下一次回收或离开这一页。
 */
export function useRecycle() {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState<readonly Result[]>([])
  const recycle = async (chosen: readonly (readonly [string, { touched: string }])[]) => {
    setBusy(true)
    const done: Result[] = []
    for (const [kernel, row] of chosen) {
      done.push({
        kernel,
        text: (await recycleSeen(kernel, row.touched, { caller, baseUrl })) ?? '收了',
      })
    }
    setResults(done)
    setBusy(false)
  }
  return { busy, results, recycle }
}

export type Recycling = ReturnType<typeof useRecycle>
