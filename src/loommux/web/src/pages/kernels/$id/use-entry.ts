/*
 * 已经不在槽位上的一格，按号从这一生的历史里取（kernel 对象的只读命令 history）。取过的留着，同一个号不再取。
 *
 * 刚被后来的格子覆盖时，kernel 里的记录线程可能还没写下它的输出（它与守护者各自收到收尾消息，没有先后），所以没写下时隔一会儿
 * 再问；问过这么多次仍没有，就照实交出，由画的一方说还没有写下。
 */
import { invokeCommand } from '@hypermorph/state'
import { useEffect, useRef, useState } from 'react'

import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import type { Entry } from '@/biz/kernel'

const TRIES = 20
const PAUSE = 100

export type Got =
  | { kind: 'entry'; entry: Entry }
  /** 这一生走到第 last 格时还没有这一格。 */
  | { kind: 'missing'; last: number | null }
  | { kind: 'failed'; message: string }

/**
 * number 为 null 时不取。交回 null 是还没到。last 是这一生此刻的最后一格：“没有这一格”只在它不变时作数，重启以后停在旧的地址上，
 * 格子从头数，迟早数到这个号。
 */
export function useEntry(
  id: string,
  era: string | null,
  number: number | null,
  last: number | null,
): { got: Got | null; retry: () => void } {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [shelf, setShelf] = useState<{ era: string | null; got: ReadonlyMap<number, Got> }>({
    era,
    got: new Map(),
  })
  const got = (number !== null && shelf.era === era && shelf.got.get(number)) || null
  const outdated = got?.kind === 'missing' && got.last !== last
  const wanted = got === null || outdated ? number : null

  // 答回来时的最后一格，经 ref 读：它在路上时来了新的一格，不为它把请求重来一遍。
  const latest = useRef(last)
  useEffect(() => {
    latest.current = last
  }, [last])

  useEffect(() => {
    if (wanted === null || era === null) return
    let alive = true
    const put = (item: Got) =>
      setShelf((last) => ({
        era,
        got: new Map(last.era === era ? last.got : []).set(wanted, item),
      }))
    const ask = async (left: number): Promise<void> => {
      const { value } = await invokeCommand(
        id,
        'history',
        { first: wanted, last: wanted },
        { caller, baseUrl },
      )
      if (!alive) return
      const [entry] = value as unknown as (Entry | undefined)[]
      if (entry === undefined) return put({ kind: 'missing', last: latest.current })
      // 一格里再执行的一格没有票，它打印的归外面那一格，历史里永远没有。
      if (entry.output !== null || entry.ticket === null || left === 0)
        return put({ kind: 'entry', entry })
      await new Promise((resolve) => setTimeout(resolve, PAUSE))
      if (alive) return ask(left - 1)
    }
    ask(TRIES).catch((error: unknown) => {
      if (alive) put({ kind: 'failed', message: commandFailure(error).message })
    })
    return () => {
      alive = false
    }
  }, [id, caller, baseUrl, era, wanted])

  const retry = () =>
    setShelf((last) => {
      const kept = new Map(last.got)
      if (number !== null) kept.delete(number)
      return { ...last, got: kept }
    })
  return { got, retry }
}
