/*
 * Agent 那扇门（docs/reference/spec.rst 的“门”）：POST kernels/{name}/cell、look 或 wait，交回醒来那一页的原文。那一页由
 * Python 画（交付规则只有一份），这里只把文字原样拿回来；页面可能挂在子路径下，所以地址相对于这一页。
 *
 * 这一页是哪一格的、为什么醒，门写在响应头上（X-Kernel-Wait-Slot、-Ticket、-Reason）：正文里读不出票号，而旁边的原文要
 * 按票号取——别人后来交了一格，槽位上的就不是这一格了。
 *
 * 「这一页是哪一格」也只听门的：接着等的那一页画的是主壳的格子，拿自己请求里的路由名当答案，就分不出一眼与接着等。
 * 路由（往哪条路敲）与槽（画的是哪一格）是两件事，各有一个名字。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

/** 请求的三条路：交一格、看一眼、接着等主壳。接着等（wait）的请求体里没有 source，只有它自己的三个说法。 */
export type Route = 'cell' | 'look' | 'wait'

/** 一页画的是哪一格：门写在 X-Kernel-Wait-Slot 上。它与三条路由不是同一个概念——接着等交回的仍是 cell 那一页。 */
export type Slot = 'cell' | 'look'

/** 交得出去的那两条路：要一段 source。 */
type Ask = Exclude<Route, 'wait'>

export interface Answer {
  /** 交给哪个 kernel 的：换一个 kernel 以后，这一页说的是别人家的格子，不能拿它给新的那一栏做对照。 */
  kernel: string
  /** 往哪条路敲的：交一格、看一眼、接着等。门没有交回一页时，读法按这条路回退（original.tsx 的 read）。 */
  route: Route
  /** 这一页画的是哪一格，取自响应头；没有交回一页时是 null（404、409、422，或没有收到回答）。 */
  slot: Slot | null
  /** HTTP 状态；0 是没有收到回答（读的人走开了，或连接断了）。 */
  status: number
  text: string
  /** 这一页是哪一格的票；接着等的一页与一眼的一页没有。 */
  ticket: string | null
  /** 为什么醒：reached、quiet、timeout、ended；没有交回一页时是 null。 */
  reason: string | null
}

const LEFT = '走开了：服务端那次等待随之取消，交出去的格子照常跑。'

const body = (route: Route, source: string) => (route === 'wait' ? {} : { source })

async function knock(
  name: string,
  route: Route,
  source: string,
  signal: AbortSignal,
): Promise<Answer> {
  const address = new URL(`kernels/${encodeURIComponent(name)}/${route}`, document.baseURI)
  try {
    const response = await fetch(address, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body(route, source)),
      signal,
    })
    const claimed = response.headers.get('X-Kernel-Wait-Slot')
    return {
      kernel: name,
      route,
      // 门只在真的交回一页时写这个头；认不出就不给它编一个默认值。
      slot: claimed === 'cell' || claimed === 'look' ? claimed : null,
      status: response.status,
      text: await response.text(),
      ticket: response.headers.get('X-Kernel-Wait-Ticket'),
      reason: response.headers.get('X-Kernel-Wait-Reason'),
    }
  } catch (error) {
    const text = signal.aborted
      ? LEFT
      : `没有收到回答：${error instanceof Error ? error.message : String(error)}`
    return { kernel: name, route, slot: null, status: 0, text, ticket: null, reason: null }
  }
}

export interface Door {
  answer: Answer | null
  /** 正在等哪一条路；等回来了画的是哪一格，看答案上的 slot。 */
  waiting: Route | null
  ask(name: string, route: Ask, source: string): void
  /** 接着等主壳此刻的这一格；已经跑完的格子不用，别的时候也没有可接着等的。 */
  resume(name: string): void
  /** 不等了：中止请求就是走开，门里替读的人等的那一次随之取消。 */
  leave(): void
}

export function useDoor(): Door {
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [waiting, setWaiting] = useState<Route | null>(null)
  const current = useRef<AbortController | null>(null)
  useEffect(() => () => current.current?.abort(), [])
  const send = useCallback((name: string, route: Route, source: string) => {
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    setWaiting(route)
    void knock(name, route, source, controller.signal).then((received) => {
      if (current.current !== controller) return
      current.current = null
      setWaiting(null)
      setAnswer(received)
    })
  }, [])
  const ask = useCallback(
    (name: string, route: Ask, source: string) => send(name, route, source),
    [send],
  )
  const resume = useCallback((name: string) => send(name, 'wait', ''), [send])
  const leave = useCallback(() => current.current?.abort(), [])
  return { answer, waiting, ask, resume, leave }
}
