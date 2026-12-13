/*
 * 一格 Agent 读到的那一页：门上的 ``GET kernels/{id}/cells/{n}/page``（docs/explanation/doors.rst 的“Agent 那扇门与自己的页面”）。那一页由
 * Python 的同一个函数画，这里只把它交回的几块原样拿来。
 */
import { useEffect, useState } from 'react'

import { useBaseUrl } from '@/components/live/watching'

/** 一段字，或一张图（base64）。 */
type Block = { text: string } | { mime: string; data: string; alt: string }

export type AgentPage =
  | { kind: 'page'; blocks: readonly Block[]; omitted: boolean }
  | { kind: 'failed'; message: string }

/** 还在跑的一格，隔这么久再取一次它写到哪里。 */
const GROWING_MS = 1_000

async function fetchPage(address: string, signal: AbortSignal): Promise<AgentPage> {
  const response = await fetch(address, { signal })
  if (!response.ok) return { kind: 'failed', message: await response.text() }
  return { kind: 'page', ...((await response.json()) as { blocks: Block[]; omitted: boolean }) }
}

/**
 * number 为 null 时不取。交回 null 是还没到；同一格的状态变了要再取一次，新的到之前交回上一份。
 *
 * ``stamp``：变了就再取的那些事实（第几次拉起、这一格的状态）。
 */
export function useAgentPage(
  id: string,
  number: number | null,
  { stamp, running }: { stamp: string; running: boolean },
): AgentPage | null {
  const baseUrl = useBaseUrl()
  const [held, setHeld] = useState<{ number: number; page: AgentPage } | null>(null)
  useEffect(() => {
    if (number === null) return
    const address = `${baseUrl}/kernels/${encodeURIComponent(id)}/cells/${number}/page`
    const leaving = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const take = () =>
      void fetchPage(address, leaving.signal)
        .catch((error: unknown): AgentPage => ({ kind: 'failed', message: String(error) }))
        .then((page) => {
          if (leaving.signal.aborted) return
          setHeld({ number, page })
          if (running) timer = setTimeout(take, GROWING_MS)
        })
    take()
    return () => {
      leaving.abort()
      clearTimeout(timer)
    }
  }, [baseUrl, id, number, stamp, running])
  return held !== null && held.number === number ? held.page : null
}
