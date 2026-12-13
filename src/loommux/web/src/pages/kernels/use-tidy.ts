/*
 * 清理闲置的两步：照条件问出一份名单，再把勾着的逐台回收。
 *
 * 名单问来以后不再自己变：按下去的那一刻，收的就是看过的这几台。每一台带着问到它时的最后操作，那以后有人用过，kernel 自己
 * 拒绝（@/biz/recycle）。描述与子 kernel 也在那一刻记下：收掉以后看板上就没有这一行了，结果还要说得出收的是谁。
 */
import { invokeCommand } from '@hypermorph/state'
import { useEffect, useRef, useState } from 'react'

import type { BoardRow, BoardRows } from '@/biz/board'
import { byGroup, descendantsOf } from '@/biz/group'
import { type Condition, isTimeless } from '@/biz/idle'
import { recycleSeen, type Where } from '@/biz/recycle'
import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'

export interface Candidate {
  id: string
  touched: string
  /** 问到它时看板上的这一行；刚好在这时没了的是 undefined。 */
  row: BoardRow | undefined
  /** 随它回收的子 kernel。 */
  along: readonly string[]
}

/** 问到的名单，或者没有问成的原因。 */
type Answer = { candidates: readonly Candidate[] } | { failure: string }

/**
 * 合条件的各台：两组各问一次。没有会话记录的一组只看最后操作；没有写最后操作时不问它，不然这一组会全部合上。
 */
async function ask(condition: Condition, where: Where) {
  const questions = [
    { group: 'declared', condition },
    ...(condition.idle_minutes === null
      ? []
      : [{ group: 'undeclared', condition: { ...condition, away_minutes: null } }]),
  ]
  const answers = await Promise.all(
    questions.map((question) => invokeCommand('board', 'select', question, where)),
  )
  return answers.flatMap(
    ({ value }) => value as unknown as readonly { kernel: string; touched: string }[],
  )
}

/** null：还没问到，或者没有写时间，不问。 */
export function useCandidates(condition: Condition, rows: BoardRows): Answer | null {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [answer, setAnswer] = useState<Answer | null>(null)
  const board = useRef(rows)
  useEffect(() => {
    board.current = rows
  }, [rows])
  const { idle_minutes, away_minutes, running } = condition
  useEffect(() => {
    const asked = { idle_minutes, away_minutes, running }
    if (isTimeless(asked)) return
    // 敲得快时，先问的可能后答：只认最后一次问的。
    let current = true
    const settle = (next: Answer) => current && setAnswer(next)
    ask(asked, { caller, baseUrl }).then(
      (picks) => {
        const ids = [...board.current.keys()]
        const candidates = picks.map(({ kernel, touched }) => ({
          id: kernel,
          touched,
          row: board.current.get(kernel),
          along: descendantsOf(ids, kernel).sort(byGroup),
        }))
        settle({ candidates: candidates.sort((left, right) => byGroup(left.id, right.id)) })
      },
      (error: unknown) => settle({ failure: commandFailure(error).message }),
    )
    return () => {
      current = false
    }
  }, [idle_minutes, away_minutes, running, caller, baseUrl])
  return isTimeless(condition) ? null : answer
}

/** 一台收了没有：null 是收了，文字是为什么没收。 */
export type Outcomes = ReadonlyMap<string, string | null>

/** 逐台回收，各自的结果各自报，一台被拒不拦着下一台。 */
export function useRecycling() {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [outcomes, setOutcomes] = useState<Outcomes>(new Map())
  const recycle = async (chosen: readonly Candidate[]) => {
    for (const { id, touched } of chosen) {
      const refused = await recycleSeen(id, touched, { caller, baseUrl })
      setOutcomes((done) => new Map(done).set(id, refused))
    }
  }
  return { outcomes, recycle }
}
