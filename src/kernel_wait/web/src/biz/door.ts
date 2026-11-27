/*
 * Agent 那扇门（docs/reference/spec.rst 的“门”）：POST kernels/{name}/cell 或 look，交回醒来那一页的原文。那一页由
 * Python 画（交付规则只有一份），这里只把文字原样拿回来；页面可能挂在子路径下，所以地址相对于这一页。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

type Slot = 'cell' | 'look'

export interface Answer {
  slot: Slot
  /** HTTP 状态；0 是没有收到回答（读的人走开了，或连接断了）。 */
  status: number
  text: string
}

const LEFT = '走开了：服务端那次等待随之取消，交出去的格子照常跑。'

async function knock(
  name: string,
  slot: Slot,
  source: string,
  signal: AbortSignal,
): Promise<Answer> {
  const address = new URL(`kernels/${encodeURIComponent(name)}/${slot}`, document.baseURI)
  try {
    const response = await fetch(address, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ source }),
      signal,
    })
    return { slot, status: response.status, text: await response.text() }
  } catch (error) {
    const text = signal.aborted
      ? LEFT
      : `没有收到回答：${error instanceof Error ? error.message : String(error)}`
    return { slot, status: 0, text }
  }
}

export interface Door {
  answer: Answer | null
  waiting: Slot | null
  ask(name: string, slot: Slot, source: string): void
  /** 不等了：中止请求就是走开，门里替读的人等的那一次随之取消。 */
  leave(): void
}

export function useDoor(): Door {
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [waiting, setWaiting] = useState<Slot | null>(null)
  const current = useRef<AbortController | null>(null)
  useEffect(() => () => current.current?.abort(), [])
  const ask = useCallback((name: string, slot: Slot, source: string) => {
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    setWaiting(slot)
    void knock(name, slot, source, controller.signal).then((received) => {
      if (current.current !== controller) return
      current.current = null
      setWaiting(null)
      setAnswer(received)
    })
  }, [])
  const leave = useCallback(() => current.current?.abort(), [])
  return { answer, waiting, ask, leave }
}
