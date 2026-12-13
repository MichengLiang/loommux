/*
 * 已经不在槽位上的一格，按号从这一生的历史里取（kernel 对象的只读命令 history）。取过的留着，同一个号不再取。
 *
 * 刚被后来的格子覆盖时，kernel 里的记录线程可能还没写下它的输出（它与守护者各自收到收尾消息，没有先后），所以没写下时隔一会儿
 * 再问；问过这么多次仍没有，就照实交出，由画的一方说还没有写下。
 */
import { invokeCommand } from '@hypermorph/state'
import { useEffect, useState } from 'react'

import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import type { Entry } from '@/biz/kernel'

const TRIES = 20
const PAUSE = 100

export type Got =
  | { kind: 'entry'; entry: Entry }
  /** 这一生没有这一格。 */
  | { kind: 'missing' }
  | { kind: 'failed'; message: string }

/** number 为 null 时不取。交回 null 是还没到。 */
export function useEntry(
  id: string,
  launch: number | null,
  number: number | null,
): { got: Got | null; retry: () => void } {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [shelf, setShelf] = useState<{ launch: number | null; got: ReadonlyMap<number, Got> }>({
    launch,
    got: new Map(),
  })
  const got = (number !== null && shelf.launch === launch && shelf.got.get(number)) || null
  const wanted = got === null ? number : null

  useEffect(() => {
    if (wanted === null || launch === null) return
    let alive = true
    const put = (item: Got) =>
      setShelf((last) => ({
        launch,
        got: new Map(last.launch === launch ? last.got : []).set(wanted, item),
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
      if (entry === undefined) return put({ kind: 'missing' })
      if (entry.output !== null || left === 0) return put({ kind: 'entry', entry })
      await new Promise((resolve) => setTimeout(resolve, PAUSE))
      if (alive) return ask(left - 1)
    }
    ask(TRIES).catch((error: unknown) => {
      if (alive) put({ kind: 'failed', message: commandFailure(error).message })
    })
    return () => {
      alive = false
    }
  }, [id, caller, baseUrl, launch, wanted])

  const retry = () =>
    setShelf((last) => {
      const kept = new Map(last.got)
      if (number !== null) kept.delete(number)
      return { ...last, got: kept }
    })
  return { got, retry }
}
