/*
 * Agent 那扇门（docs/reference/spec.rst 的“门”）：POST kernels/{name}/cell、look 或 wait，交回醒来那一页的原文。那一页由
 * Python 画（交付规则只有一份），这里只把文字原样拿回来；页面可能挂在子路径下，所以地址相对于这一页。
 *
 * 这一页是哪一格的、为什么醒，门写在响应头上（X-Kernel-Wait-Slot、-Ticket、-Reason）：正文里读不出票号，而旁边的原文要
 * 按票号取——别人后来交了一格，槽位上的就不是这一格了。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

/** 三条路由各是一种页。接着等（wait）的请求体里没有 source，只有它自己的三个说法。 */
export type Slot = 'cell' | 'look' | 'wait'

/** 交得出去的那两种：要一段 source。 */
type Ask = Exclude<Slot, 'wait'>

export interface Answer {
  slot: Slot
  /** HTTP 状态；0 是没有收到回答（读的人走开了，或连接断了）。 */
  status: number
  text: string
  /** 这一页是哪一格的票；接着等的一页与一眼的一页没有。 */
  ticket: string | null
  /** 为什么醒：reached、quiet、timeout、ended；没有交回一页时是 null。 */
  reason: string | null
}

const LEFT = '走开了：服务端那次等待随之取消，交出去的格子照常跑。'

const body = (slot: Slot, source: string) => (slot === 'wait' ? {} : { source })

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
      body: JSON.stringify(body(slot, source)),
      signal,
    })
    return {
      slot,
      status: response.status,
      text: await response.text(),
      ticket: response.headers.get('X-Kernel-Wait-Ticket'),
      reason: response.headers.get('X-Kernel-Wait-Reason'),
    }
  } catch (error) {
    const text = signal.aborted
      ? LEFT
      : `没有收到回答：${error instanceof Error ? error.message : String(error)}`
    return { slot, status: 0, text, ticket: null, reason: null }
  }
}

export interface Door {
  answer: Answer | null
  waiting: Slot | null
  ask(name: string, slot: Ask, source: string): void
  /** 接着等主壳此刻的这一格；已经跑完的格子不用，别的时候也没有可接着等的。 */
  resume(name: string): void
  /** 不等了：中止请求就是走开，门里替读的人等的那一次随之取消。 */
  leave(): void
}

export function useDoor(): Door {
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [waiting, setWaiting] = useState<Slot | null>(null)
  const current = useRef<AbortController | null>(null)
  useEffect(() => () => current.current?.abort(), [])
  const send = useCallback((name: string, slot: Slot, source: string) => {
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
  const ask = useCallback(
    (name: string, slot: Ask, source: string) => send(name, slot, source),
    [send],
  )
  const resume = useCallback((name: string) => send(name, 'wait', ''), [send])
  const leave = useCallback(() => current.current?.abort(), [])
  return { answer, waiting, ask, resume, leave }
}
