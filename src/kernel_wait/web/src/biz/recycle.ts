/*
 * 回收一个 kernel，带上回收的人看到的最后操作（docs/explanation/recycling.rst 的“最后操作与回收”）：看到以后有人用过它，
 * kernel 在锁里核对、拒绝，这里交回它的原话。批量回收（recycle-bar.tsx）与 kernel 卡片（recycle-button.tsx）走这同一条路。
 *
 * seen 原样传状态里收到的字符串：Python 的 ISO 带微秒，经 Date 往返只剩毫秒，就对不上了。
 */
import { invokeCommand } from '@hypermorph/state'

import { commandFailure } from '@/components/live/use-live'

export interface Where {
  caller: string | null
  baseUrl: string
}

/** 收了交回 null；被拒（在你看到以后又被操作过、已经在回收……）交回拒绝的原话。 */
export async function recycleSeen(
  name: string,
  seen: string,
  where: Where,
): Promise<string | null> {
  try {
    await invokeCommand(name, 'recycle', { seen }, where)
    return null
  } catch (error) {
    return commandFailure(error).message
  }
}
