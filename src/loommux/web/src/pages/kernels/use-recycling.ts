/*
 * 一起回收几台：清理闲置的名单与列表里勾着的，都是这一份。
 *
 * 一台记着列出它时的最后操作，那以后有人用过，kernel 自己拒绝（@/biz/recycle）。描述与子 kernel 也在那一刻记下：收掉以后
 * 看板上就没有这一行了，结果还要说得出收的是谁。
 */
import { useState } from 'react'

import type { BoardRow, BoardRows } from '@/biz/board'
import { byGroup, descendantsOf } from '@/biz/group'
import { recycleSeen } from '@/biz/recycle'
import { useBaseUrl, useCaller } from '@/components/live/watching'

export interface Candidate {
  id: string
  touched: string
  /** 列出它时看板上的这一行；刚好在这时没了的是 undefined。 */
  row: BoardRow | undefined
  /** 随它回收的子 kernel。 */
  along: readonly string[]
}

export const candidateOf = (id: string, touched: string, rows: BoardRows): Candidate => ({
  id,
  touched,
  row: rows.get(id),
  along: descendantsOf([...rows.keys()], id).sort(byGroup),
})

/** 回收这几台，一共带走多少台。 */
export const countOf = (candidates: readonly Candidate[]) =>
  candidates.reduce((sum, { along }) => sum + 1 + along.length, 0)

/** 一台收了没有：null 是收了，文字是为什么没收。 */
export type Outcomes = ReadonlyMap<string, string | null>

/** 逐台回收，各自的结果各自报，一台被拒不拦着下一台。 */
export function useRecycling() {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [outcomes, setOutcomes] = useState<Outcomes>(new Map())
  const recycle = async (candidates: readonly Candidate[]): Promise<Outcomes> => {
    const done = new Map<string, string | null>()
    for (const { id, touched } of candidates) {
      done.set(id, await recycleSeen(id, touched, { caller, baseUrl }))
      setOutcomes(new Map(done))
    }
    return done
  }
  return { outcomes, recycle, forget: () => setOutcomes(new Map()) }
}
