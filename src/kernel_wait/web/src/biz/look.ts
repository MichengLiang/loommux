/*
 * 这一生翻到哪儿了：正看着历史里的哪一格，以及按格子号取回来的答案。
 *
 * 取数是按号取的（history(first=n, last=n)），所以答案按号收着；同一个号取过一次就不再取。格子号只在一条命里唯一，重启
 * 换了这一生，上一生的答案与正看着的那一格就都不作数——这里不做清理，读的时候认一下这份数据是哪一生的。
 *
 * 「读者点了哪一格」与「屏幕上画着哪一格」是两件事，分在 chosen 与 showing 上。chosen 管索引：高亮、aria-pressed、Index
 * 里“此刻”的判断都跟着它，点下去同一帧就动。showing 管这一块画什么：只有新的那一格到了才整块换掉。两者通常相等，不
 * 相等的那一段就是取数——那一段屏幕不动，点的那一下由索引自己回答。
 *
 * 为什么非要分开：把取数这一段画成一句“正在从历史里取 In[n] 这一格…”，就是先整块换成一行、再换回来。实测点一个没取过
 * 的号，卡片 681 → 266 → 681，下面那张卡片 1138 → 723 → 1138；快的时候那一行只活一帧，而它本身就是要拿掉的那一帧。
 */
import { useCallback, useState } from 'react'

import type { Entry } from './kernel'

export interface Look {
  /** 这一份缓存属于哪一次拉起：历史随这一生，重启或回收就删掉。 */
  launch: number | null
  /** 读者点了哪一格；null 是槽位里此刻这一格。索引跟着它。 */
  chosen: number | null
  /** 屏幕上正画着哪一格；null 是画槽位里此刻这一格。这一块画什么跟着它。 */
  showing: number | null
  /** 按格子号取回来的那一格；null 是 history 交回空列表——这一生没有这个号。 */
  byNumber: ReadonlyMap<number, Entry | null>
}

const NOTHING: ReadonlyMap<number, Entry | null> = new Map()

/** 这一生从空的一份算起：换了这一生，上一生的答案与正看着的那两样都不作数。 */
const fresh = (launch: number | null): Look => ({
  launch,
  chosen: null,
  showing: null,
  byNumber: NOTHING,
})

/** 屏幕上那一格现在是什么：没取回来、这一生没有它，或者就是它。 */
export type Looked =
  | { kind: 'failed'; number: number }
  | { kind: 'missing'; number: number }
  | { kind: 'entry'; entry: Entry }

/**
 * 屏幕上那一格现在是什么。
 *
 * 缓存里没有它的那一格只有一条来路：那一次往返没取回来。取回来了的都按号写进缓存——交回空列表“这一生没有它”也算取
 * 回来了（再点它不必再问一遍）；没取回来不写，那是那一次往返的失败，不是这一格的事实，再点它要再试一次。所以缓存里
 * 没有它的这一格里说的正是“没取回来”。
 */
export function lookedAt(
  showing: number | null,
  byNumber: ReadonlyMap<number, Entry | null>,
): Looked | null {
  if (showing === null) return null
  if (!byNumber.has(showing)) return { kind: 'failed', number: showing }
  const entry = byNumber.get(showing)
  return entry ? { kind: 'entry', entry } : { kind: 'missing', number: showing }
}

export function useLook(launch: number | null) {
  const [look, setLook] = useState(() => fresh(launch))
  const here: Look = look.launch === launch ? look : fresh(launch)
  /** 改写这一份：换了一生时从空的一份算起，哪儿都不必先清一遍。 */
  const change = useCallback(
    (edit: (base: Look) => Look) =>
      setLook((current) => edit(current.launch === launch ? current : fresh(launch))),
    [launch],
  )
  /** 索引点过去：点了哪一格同一帧动，屏幕仍画着原来那一格——那一格还没到。 */
  const point = (chosen: number) => change((base) => ({ ...base, chosen }))
  /** 索引与屏幕一起换；null 是回到槽位里此刻这一格。按号缓存里有它时走这一条，同一帧就换。 */
  const at = (number: number | null) =>
    change((base) => ({ ...base, chosen: number, showing: number }))
  /** 取回来了：屏幕换成这一格，答案在同一次写里进缓存（null 是这一生没有它）。 */
  const land = (number: number, entry: Entry | null) =>
    change((base) => ({
      ...base,
      showing: number,
      byNumber: new Map(base.byNumber).set(number, entry),
    }))
  /** 没取回来：屏幕换成这一格，缓存里什么都不留（见 lookedAt 的那一段）。 */
  const miss = (number: number) => change((base) => ({ ...base, showing: number }))
  /** 取回来的一格按号收着，屏幕不动：探测顺手预取的那一格这样进来。 */
  const remember = useCallback(
    (number: number, entry: Entry | null) =>
      change((base) => ({ ...base, byNumber: new Map(base.byNumber).set(number, entry) })),
    [change],
  )
  return { here, point, at, land, miss, remember }
}
