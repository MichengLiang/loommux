/*
 * 清理闲置的名单：照条件问出来。
 *
 * 问来以后不再自己变：按下去的那一刻，收的就是看过的这几台，每一台带着问到它时的最后操作。
 */
import { invokeCommand } from '@hypermorph/state'
import { useEffect, useRef, useState } from 'react'

import type { BoardRows } from '@/biz/board'
import { byGroup } from '@/biz/group'
import { type Condition, isTimeless } from '@/biz/idle'
import type { Pick } from '@/biz/objects.generated'
import type { Where } from '@/biz/recycle'
import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'

import { type Candidate, candidateOf } from './use-recycling'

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
  return answers.flatMap(({ value }) => value as unknown as readonly Pick[])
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
        const candidates = picks.map(({ kernel, touched }) =>
          candidateOf(kernel, touched, board.current),
        )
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
