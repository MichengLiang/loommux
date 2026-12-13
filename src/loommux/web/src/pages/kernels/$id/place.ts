/*
 * 在这台 kernel 里看到哪里，写在地址的问号后面（docs/explanation/pages.rst 的“Kernel 详情：一屏里的三栏”）：``cell`` 是哪一格，
 * ``watch`` 是哪个监视，``look`` 是最近一眼；都没有写就是最新一格。``view=agent`` 是看 Agent 读到的，换一格时留着。
 */
import { useMemo } from 'react'

import { useQueryState } from '@/shell/use-hash-route'

/** 列表的三面，与各自正看着的那一条。 */
export type Place =
  /** number 为 null：没有点过哪一格，跟着最新的走。 */
  | { face: 'cells'; number: number | null }
  /** name 是空的：一个监视都没有时翻到了这一面。 */
  | { face: 'watches'; name: string }
  | { face: 'look' }

export const LATEST: Place = { face: 'cells', number: null }

/** 一处的地址；列表的行、按钮与交格子以后去的都是它。 */
export function addressOf(id: string, place: Place, agent: boolean): string {
  const query = new URLSearchParams()
  if (place.face === 'cells' && place.number !== null) query.set('cell', String(place.number))
  if (place.face === 'watches') query.set('watch', place.name)
  if (place.face === 'look') query.set('look', 'latest')
  if (agent) query.set('view', 'agent')
  const text = query.toString()
  return `#/kernels/${encodeURIComponent(id)}${text && `?${text}`}`
}

/** 地址是人能手改的：不是格子号的当作没有写；15 位以内的整数 Number 才存得准。 */
const numberOf = (text: string | null) =>
  text !== null && /^[1-9]\d{0,14}$/.test(text) ? Number(text) : null

export function usePlace(): { place: Place; agent: boolean } {
  const [cell] = useQueryState('cell')
  const [watch] = useQueryState('watch')
  const [look] = useQueryState('look')
  const [view] = useQueryState('view')
  const place = useMemo<Place>(() => {
    if (watch !== null) return { face: 'watches', name: watch }
    if (look !== null) return { face: 'look' }
    return { face: 'cells', number: numberOf(cell) }
  }, [cell, watch, look])
  return { place, agent: view === 'agent' }
}
