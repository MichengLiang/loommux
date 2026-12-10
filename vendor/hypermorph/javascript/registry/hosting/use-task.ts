import { useEffect, useMemo, useRef, useState } from 'react'
import type { HostingLive } from './use-hosting'
import type { Detail, Ending, HostingState, Phase } from './types'

/*
 * 看一件，不论它此刻在哪里（hypermorph 的 docs/explanation/hosting.rst“看板：管家被看见的样子”）。
 *
 * 一件排着时在 queued，在飞时在 flights，落了地以后两处都没有，在档案里。它在板上时读板上那一项，跟着观察长；
 * 不在板上了，经 detail 取一次。刚落地的那一刻板上已经没有它、回答还没到，交回板上看到的最后一版，屏幕不闪成空白；
 * 档案里也没有时（撤回的意图从没发出过，不进档案），最后一版只说明它曾经是谁：标成 gone，连同 detail 说的原因交回。
 * 认出撤回靠问 detail，不靠“从 queued 消失又不在 flights 与 recent”去猜：慢的读者会跳过中间状态，跳过的那段里落地的
 * 多过 recent 的长度，它就是落了地、被挤出板子的一件。
 *
 * 看板、看一件与应用自己画的部分读同一个结果：在页面上调一次，交给它们。
 */

/** 一件在哪里：gone 是板上没有、档案里也没有（撤回的一件），只剩身份，没有此刻。 */
export type Where = 'queued' | 'flying' | 'landed' | 'gone'

/** 一件的全部，三处来源读成同一个形状。排着的还没有输出与此刻；阶段只在飞行中有，结局只在落地以后有。 */
export interface Task {
  id: string
  where: Where
  group: string
  business: string
  params: Record<string, unknown>
  phase: Phase | null
  ending: Ending | null
  streams: Record<string, string>
  log: string[]
  now: unknown
  version: number | null
  /** 落了地的一件用的那一版公开配置；还在板上时为 null。 */
  settings: Record<string, unknown> | null
  error: string | null
}

export interface TaskSight {
  /** 此刻能画的那一版；还什么都没看到时为 null。哪里都没有时是最后一版改成 gone，从没看到过时为 null。 */
  task: Task | null
  /** 不在板上、detail 还在路上：task 是板上看到的最后一版，或者 null。 */
  fetching: boolean
  /** 板上没有、detail 也取不到时，detail 交回的原因。 */
  reason: string | null
}

export function useTask(hosting: HostingLive, taskId: string): TaskSight {
  const onBoard = useMemo(() => fromBoard(hosting.state, taskId), [hosting.state, taskId])
  // 板上最后一版记在 ref 里：落地的那一次渲染读的是上一次渲染留下的。记成 state 会让每一帧多排一次渲染，
  // 帧比渲染来得快时越过 React 的嵌套更新上限（use-live.ts 里同一个教训，seekcrowd#010）。
  const seen = useRef<Task | null>(null)
  useEffect(() => {
    if (onBoard !== null) seen.current = onBoard
  }, [onBoard])
  const [fetched, setFetched] = useState<{ id: string; task: Task | null; reason: string | null } | null>(null)
  // 视图模型每一帧都是新的，detail 这条命令的对象也跟着换；取数只看“该不该取”，命令从 ref 读此刻的那一个。
  const detail = hosting.command('detail')
  const invoke = hosting.live.invoke
  const latest = useRef({ detail, invoke })
  useEffect(() => {
    latest.current = { detail, invoke }
  })
  const off = hosting.state !== null && detail !== undefined && onBoard === null
  useEffect(() => {
    if (!off) return
    let current = true
    const { detail, invoke } = latest.current
    if (detail === undefined) return
    void invoke(detail, { task_id: taskId }).then((outcome) => {
      if (!current) return
      setFetched(
        outcome.ok
          ? { id: taskId, task: fromDetail(outcome.value as Detail), reason: null }
          : { id: taskId, task: null, reason: outcome.message },
      )
    })
    return () => {
      current = false
    }
  }, [off, taskId])

  if (onBoard !== null) return { task: onBoard, fetching: false, reason: null }
  const last = seen.current?.id === taskId ? seen.current : null
  const answer = fetched?.id === taskId ? fetched : null
  if (answer === null) return { task: last, fetching: off, reason: null }
  if (answer.task !== null) return { task: answer.task, fetching: false, reason: null }
  return { task: last === null ? null : { ...last, where: 'gone' }, fetching: false, reason: answer.reason }
}

function fromBoard(state: HostingState | null, id: string): Task | null {
  if (state === null) return null
  const flight = state.flights[id]
  if (flight !== undefined) {
    const { group, business, params, phase, streams, log, now, version } = flight
    return { id, where: 'flying', group, business, params, phase, ending: null, streams, log, now, version, settings: null, error: null }
  }
  for (const [group, intents] of Object.entries(state.queued)) {
    const intent = intents.find((item) => item.id === id)
    if (intent !== undefined) {
      const { business, params } = intent
      return { id, where: 'queued', group, business, params, phase: null, ending: null, streams: {}, log: [], now: null, version: null, settings: null, error: null }
    }
  }
  return null
}

/** detail 交回的一件：在飞的那一刻（板上还没跟上）它是飞行中，否则是落了地的那一行。 */
function fromDetail(detail: Detail): Task {
  const { ending, ...rest } = detail
  return ending === 'flying' ? { ...rest, where: 'flying', ending: null } : { ...rest, where: 'landed', ending, phase: null }
}
