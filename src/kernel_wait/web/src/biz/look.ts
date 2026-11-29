/*
 * 这一生翻到哪儿了：正看着历史里的哪一格，以及按格子号取回来的答案。
 *
 * 取数是按号取的（history(first=n, last=n)），所以答案按号收着；同一个号取过一次就不再取。格子号只在一条命里唯一，重启
 * 换了这一生，上一生的答案与正看着的那一格就都不作数——这里不做清理，读的时候认一下这份数据是哪一生的。
 */
import { useCallback, useState } from 'react'

import type { Entry } from './kernel'

export interface Look {
  /** 这一份缓存属于哪一次拉起：历史随这一生，重启或回收就删掉。 */
  launch: number | null
  /** 正看着历史里的哪一格；null 是看着槽位里这一格。 */
  chosen: number | null
  /** 按格子号取回来的那一格；null 是 history 交回空列表——这一生没有这个号。 */
  byNumber: ReadonlyMap<number, Entry | null>
}

const NOTHING: ReadonlyMap<number, Entry | null> = new Map()

export type Looked =
  | { kind: 'waiting'; number: number }
  | { kind: 'missing'; number: number }
  | { kind: 'entry'; entry: Entry }

/** 正看着的那一格现在是什么：还没取回来、这一生没有它，或者就是它。 */
export function lookedAt(
  chosen: number | null,
  byNumber: ReadonlyMap<number, Entry | null>,
): Looked | null {
  if (chosen === null) return null
  if (!byNumber.has(chosen)) return { kind: 'waiting', number: chosen }
  const entry = byNumber.get(chosen)
  return entry ? { kind: 'entry', entry } : { kind: 'missing', number: chosen }
}

export function useLook(launch: number | null) {
  const [look, setLook] = useState<Look>({ launch, chosen: null, byNumber: NOTHING })
  const here: Look = look.launch === launch ? look : { launch, chosen: null, byNumber: NOTHING }
  /** 正看着哪一格；chosen 为 null 是回到槽位里这一格。 */
  const at = (chosen: number | null) =>
    setLook((current) => ({
      launch,
      chosen,
      byNumber: current.launch === launch ? current.byNumber : NOTHING,
    }))
  /** 取回来的一格按号收着。 */
  const remember = useCallback(
    (number: number, entry: Entry | null) =>
      setLook((current) => {
        const base: Look =
          current.launch === launch ? current : { launch, chosen: null, byNumber: NOTHING }
        return { ...base, byNumber: new Map(base.byNumber).set(number, entry) }
      }),
    [launch],
  )
  return { here, at, remember }
}
